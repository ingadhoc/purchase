from lxml import etree
from odoo import Command
from odoo.addons.purchase_stock.tests.common import PurchaseTestCommon
from odoo.exceptions import UserError
from odoo.tests import Form


class TestCancelRemaining(PurchaseTestCommon):
    """Cobertura de "Cancelar remanente" (button_cancel_remaining) en compras.

    Al cancelar remanente NO debe quedar (ni generarse) recepción pendiente del proveedor:
      * Ticket 124773: tras una devolución con reembolso quedaba un IN pendiente vivo, inflando
        el pronóstico de unidades a recibir.
      * Ticket 124957: cuando el move negativo no neteaba, se generaba una contra-entrega (OUT) al
        proveedor en lugar de cancelar el remanente.

    Se valida en recepción de 1, 2 y 3 pasos: el remanente vive siempre en el move de primer paso
    (proveedor->entrada) y debe quedar cancelado, preservando lo ya recibido en tránsito a stock.
    """

    # Run as admin, as in 19: these tests set up warehouses, routes, BoMs and sale orders
    _test_user_groups = ()

    STEPS = ("one_step", "two_steps", "three_steps")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({"name": "Cancel Remaining Vendor"})
        cls.warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.env.company.id)], limit=1)

    # ------------------------------------------------------------------ helpers
    def _product(self, name):
        return self.env["product.product"].create({"name": name, "type": "consu", "is_storable": True})

    def _confirm_po(self, product, qty):
        po = self.env["purchase.order"].create(
            {
                "partner_id": self.partner.id,
                "picking_type_id": self.warehouse.in_type_id.id,
                "order_line": [
                    Command.create(
                        {
                            "product_id": product.id,
                            "product_qty": qty,
                            "price_unit": 10.0,
                            "name": product.name,
                        }
                    )
                ],
            }
        )
        po.button_confirm()
        return po

    def _chain(self, line):
        """Toda la cadena de moves de la línea (en 2/3 pasos los internos cuelgan por move_dest_ids)."""
        line.invalidate_recordset()
        chain = frontier = line.move_ids
        while frontier:
            frontier = (frontier.move_dest_ids | frontier.move_orig_ids) - chain
            chain |= frontier
        return chain

    def _validate(self, picking, qty=None, backorder=True):
        if picking.state not in ("assigned", "partially_available"):
            picking.action_assign()
        for move in picking.move_ids.filtered(lambda m: m.state not in ("done", "cancel")):
            move.quantity = move.product_uom_qty if qty is None else qty
            move.picked = True
        res = picking.with_context(purchase_return_close=False).button_validate()
        if isinstance(res, dict) and res.get("res_model") == "stock.backorder.confirmation":
            wizard = self.env[res["res_model"]].with_context(**res["context"]).create({})
            wizard.process() if backorder else wizard.process_cancel_backorder()

    def _receive_full(self, po):
        """Recibe la cantidad pedida hasta stock, empujando toda la cadena (1/2/3 pasos)."""
        for _i in range(8):
            pickings = po.picking_ids.filtered(lambda p: p.state not in ("done", "cancel"))
            for picking in pickings:
                picking.action_assign()
            ready = pickings.filtered(lambda p: p.state in ("assigned", "partially_available"))
            if not ready:
                break
            for picking in ready:
                self._validate(picking)

    def _receive_partial_at_input(self, po, qty):
        """Recibe parcialmente en el primer picking (proveedor->entrada) y deja backorder."""
        picking = po.picking_ids.filtered(
            lambda p: p.picking_type_id.code == "incoming" and p.state not in ("done", "cancel")
        ).sorted("id")[:1]
        self._validate(picking, qty=qty, backorder=True)

    def _return(self, po, qty, to_refund=True, validate=True):
        receipt = po.picking_ids.filtered(lambda p: p.picking_type_id.code == "incoming" and p.state == "done").sorted(
            "id"
        )[-1:]
        return_picking = self.env["stock.picking"].browse(receipt.action_return()["res_id"])
        return_picking.move_ids.write({"product_uom_qty": qty, "to_refund": to_refund})
        return_picking.action_confirm()
        if validate:
            self._validate(return_picking)
        return return_picking

    # -------------------------------------------------------------- assertions
    def _assert_no_vendor_pending(self, line):
        """No debe quedar recepción pendiente DEL PROVEEDOR ni contra-entrega al proveedor."""
        chain = self._chain(line)
        vendor_pending = chain.filtered(
            lambda m: m.state not in ("done", "cancel")
            and m.location_id.usage == "supplier"
            and not m._is_exchange_receipt()
        )
        self.assertFalse(vendor_pending, "quedó recepción pendiente del proveedor tras cancelar remanente")
        out_to_vendor = chain.filtered(
            lambda m: m.state not in ("done", "cancel")
            and m.location_dest_id.usage == "supplier"
            and not m._is_exchange_receipt()
        )
        self.assertFalse(out_to_vendor, "quedó una contra-entrega (OUT) al proveedor tras cancelar remanente")
        self.assertAlmostEqual(line.product_qty, line.qty_received + line._get_pending_exchange_qty())

    # -------------------------------------------------------------------- tests
    def test_partial_receipt_cancel_remaining(self):
        """Caso base sin devoluciones: recibir parcial y cancelar remanente cierra la línea, en 1/2/3 pasos."""
        for steps in self.STEPS:
            with self.subTest(steps=steps):
                self.warehouse.reception_steps = steps
                product = self._product("CR base %s" % steps)
                po = self._confirm_po(product, 6)
                line = po.order_line
                self._receive_partial_at_input(po, 2)
                line.button_cancel_remaining()
                self._assert_no_vendor_pending(line)
                self.assertEqual(line.product_qty, 2)

    def test_return_refund_then_cancel_remaining(self):
        """Ticket 124773: recibir todo, devolver con reembolso, subir la cantidad y cancelar remanente
        no debe dejar (ni inflar) el IN pendiente, en 1/2/3 pasos."""
        for steps in self.STEPS:
            with self.subTest(steps=steps):
                self.warehouse.reception_steps = steps
                product = self._product("CR 124773 %s" % steps)
                po = self._confirm_po(product, 4)
                line = po.order_line
                self._receive_full(po)
                self._return(po, 4, to_refund=True)
                line.invalidate_recordset()
                line.product_qty = 6
                line.button_cancel_remaining()
                self._assert_no_vendor_pending(line)

    def test_open_return_not_cancelled(self):
        """Con una devolución al proveedor abierta (sin validar), cancelar remanente pide validarla o
        cancelarla primero y no toca nada; una devolución sin reembolso no bloquea y no se cancela."""
        for to_refund in (True, False):
            with self.subTest(to_refund=to_refund):
                self.warehouse.reception_steps = "one_step"
                product = self._product("CR open return %s" % to_refund)
                po = self._confirm_po(product, 10)
                line = po.order_line
                self._receive_partial_at_input(po, 6)  # deja backorder de 4 = remanente a cancelar
                open_return = self._return(po, 2, to_refund=to_refund, validate=False)
                self.assertNotIn(open_return.state, ("done", "cancel"))
                if to_refund:
                    with self.assertRaises(UserError):
                        line.button_cancel_remaining()
                    self.assertEqual(line.product_qty, 10)
                    continue
                line.button_cancel_remaining()
                open_return.invalidate_recordset()
                self.assertNotEqual(
                    open_return.state, "cancel", "cancelar remanente canceló una devolución abierta en curso"
                )
                forward_pending = self._chain(line).filtered(
                    lambda m: m.state not in ("done", "cancel")
                    and m.location_id.usage == "supplier"
                    and not m.origin_returned_move_id
                )
                self.assertFalse(forward_pending, "no se canceló el remanente forward del proveedor")

    def test_received_goods_preserved(self):
        """Cancelar remanente no debe cancelar lo ya recibido: en 2/3 pasos el tránsito interno sobrevive."""
        self.warehouse.reception_steps = "two_steps"
        product = self._product("CR preserva")
        po = self._confirm_po(product, 6)
        line = po.order_line
        self._receive_partial_at_input(po, 2)
        line.button_cancel_remaining()
        chain = self._chain(line)
        internal_alive = chain.filtered(
            lambda m: m.state not in ("done", "cancel")
            and m.location_id.usage in ("internal", "transit")
            and m.location_dest_id.usage in ("internal", "transit")
        )
        self.assertTrue(internal_alive, "se canceló por error la mercadería recibida en tránsito a stock")
        self.assertAlmostEqual(sum(internal_alive.mapped("product_uom_qty")), 2)

    def _subcontracted_product(self, name):
        """Storable product with a subcontracting BoM (subcontractor: self.partner) whose component
        is resupplied on order. Skips the test when mrp_subcontracting is not installed."""
        resupply_route = self.env.ref("mrp_subcontracting.route_resupply_subcontractor_mto", raise_if_not_found=False)
        if not resupply_route:
            self.skipTest("mrp_subcontracting is not installed")
        component = self._product("%s component" % name)
        resupply_route.product_selectable = True
        component.route_ids = [Command.link(resupply_route.id)]
        finished = self._product(name)
        bom = self.env["mrp.bom"].create(
            {
                "product_tmpl_id": finished.product_tmpl_id.id,
                "type": "subcontract",
                "subcontractor_ids": [Command.link(self.partner.id)],
                "bom_line_ids": [Command.create({"product_id": component.id, "product_qty": 1})],
            }
        )
        return finished, bom

    def _open_moves_of_order(self, po, exclude=None):
        return self.env["stock.move"].search(
            [("reference_ids", "in", po.reference_ids.ids), ("state", "not in", ("done", "cancel"))]
        ) - (exclude or self.env["stock.move"])

    def test_subcontracted_cancel_remaining_nothing_received(self):
        """Subcontracting: cancel remaining with nothing received must not raise and must cancel the
        whole receipt chain (1/2/3 steps), the subcontracting MO and the resupply, so the line can be
        re-ordered with the new BoM."""
        for steps in self.STEPS:
            with self.subTest(steps=steps):
                self.warehouse.reception_steps = steps
                finished, bom = self._subcontracted_product("CR subcontract %s" % steps)
                po = self._confirm_po(finished, 10)
                line = po.order_line
                production = self.env["mrp.production"].search([("product_id", "=", finished.id)])
                resupply = production.picking_ids
                self.assertTrue(resupply, "no resupply picking was created for the subcontracting MO")
                # the BoM changes after the order was confirmed
                new_comp = self._product("CR subcontract new component %s" % steps)
                bom.bom_line_ids = [Command.clear(), Command.create({"product_id": new_comp.id, "product_qty": 1})]

                line.button_cancel_remaining()

                self.assertEqual(line.product_qty, 0)
                self.assertFalse(self._open_moves_of_order(po), "a receipt leg was left open")
                self.assertEqual(production.state, "cancel")
                self.assertEqual(resupply.state, "cancel")

                # ordering again takes the current BoM
                line.product_qty = 10
                new_production = self.env["mrp.production"].search(
                    [("product_id", "=", finished.id), ("state", "!=", "cancel")]
                )
                self.assertEqual(new_production.move_raw_ids.product_id, new_comp)

    def test_subcontracted_recorded_production_blocks_cancel_remaining(self):
        """If the subcontractor already recorded production, cancel remaining stops with a message
        instead of cancelling the MO and losing what was recorded."""
        self.warehouse.reception_steps = "one_step"
        # In 20 the MO is in progress once a component is consumed; without work orders it never gets to_close
        for state in ("progress",):
            with self.subTest(state=state):
                finished, _bom = self._subcontracted_product("CR subcontract recorded %s" % state)
                po = self._confirm_po(finished, 10)
                line = po.order_line
                production = self.env["mrp.production"].search([("product_id", "=", finished.id)])
                production.move_raw_ids.picked = True
                self.assertEqual(production.state, state)

                with self.assertRaisesRegex(UserError, production.name):
                    line.button_cancel_remaining()
                self.assertEqual(line.product_qty, 10)
                self.assertNotEqual(production.state, "cancel")

    def test_subcontracted_partial_receipt_cancel_remaining(self):
        """Subcontracting with a partial receipt: cancel remaining cancels the pending receipt and its
        MO, and keeps the internal legs (2/3 steps) that bring the received goods to stock."""
        for steps in self.STEPS:
            with self.subTest(steps=steps):
                self.warehouse.reception_steps = steps
                finished, _bom = self._subcontracted_product("CR subcontract partial %s" % steps)
                po = self._confirm_po(finished, 10)
                line = po.order_line
                self._receive_partial_at_input(po, 4)

                line.button_cancel_remaining()

                self.assertEqual(line.product_qty, 4)
                self.assertFalse(
                    self._open_moves_of_order(po).filtered("purchase_line_id"), "the pending receipt was left open"
                )
                self.assertFalse(
                    self.env["mrp.production"].search(
                        [("product_id", "=", finished.id), ("state", "not in", ("done", "cancel"))]
                    ),
                    "the MO of the pending quantity was left open",
                )
                internal_alive = self._open_moves_of_order(po).filtered(
                    lambda m: m.location_id.usage == "internal"
                    and m.location_dest_id.usage == "internal"
                    and not m.location_dest_id.is_subcontract()
                )
                if steps == "one_step":
                    self.assertFalse(internal_alive)
                else:
                    self.assertAlmostEqual(sum(internal_alive.mapped("product_uom_qty")), 4)

    def test_subcontracted_cancel_remaining_keeps_sale_delivery(self):
        """Subcontracting bought on order for a sale: cancel remaining on the purchase cancels the
        receipt chain (1/2/3 steps) but not the customer delivery, as core's netting does not either."""
        if "sale_line_id" not in self.env["stock.move"]._fields:
            self.skipTest("sale_stock is not installed")
        self.warehouse.delivery_steps = "ship_only"
        mto_route = self.warehouse.mto_pull_id.route_id
        mto_route.active = True
        mto_route.product_selectable = True
        self.warehouse.buy_pull_id.route_id.product_selectable = True
        for steps in self.STEPS:
            with self.subTest(steps=steps):
                self.warehouse.reception_steps = steps
                # the purchase line takes it from the buy rule; with it on, a plain cancel would reach the delivery
                self.warehouse.buy_pull_id.propagate_cancel = True
                finished, _bom = self._subcontracted_product("CR subcontract MTO %s" % steps)
                finished.route_ids = [
                    Command.link(mto_route.id),
                    Command.link(self.warehouse.buy_pull_id.route_id.id),
                ]
                finished.seller_ids = [Command.create({"partner_id": self.partner.id, "price": 10.0})]
                sale_vals = {
                    "partner_id": self.env["res.partner"].create({"name": "CR customer"}).id,
                    "order_line": [Command.create({"product_id": finished.id, "product_uom_qty": 5})],
                }
                # sale exception rules installed in the build must not block this confirmation
                if "ignore_exception" in self.env["sale.order"]._fields:
                    sale_vals["ignore_exception"] = True
                sale = self.env["sale.order"].create(sale_vals)
                sale.action_confirm()
                delivery_move = sale.order_line.move_ids
                line = self.env["purchase.order.line"].search([("product_id", "=", finished.id)])
                self.assertEqual(len(line), 1, "the sale did not generate the purchase to the subcontractor")
                line.order_id.button_confirm()
                self.assertTrue(line.propagate_cancel)
                self.assertIn(delivery_move, self._chain(line))

                line.button_cancel_remaining()

                self.assertFalse(
                    self._open_moves_of_order(line.order_id, exclude=delivery_move), "a receipt leg was left open"
                )
                self.assertNotEqual(delivery_move.state, "cancel", "cancel remaining cancelled the customer delivery")

    def test_cancel_remaining_on_locked_order(self):
        """A locked purchase order can cancel its remaining quantity and stays locked."""
        self.warehouse.reception_steps = "one_step"
        product = self._product("CR locked")
        po = self._confirm_po(product, 6)
        line = po.order_line
        self._receive_partial_at_input(po, 2)
        po.button_lock()
        line.button_cancel_remaining()
        self._assert_no_vendor_pending(line)
        self.assertEqual(line.product_qty, 2)
        self.assertTrue(po.locked)

    def test_cancel_remaining_more_invoiced_than_received(self):
        """With more billed than received, cancel remaining lowers the line and leaves the vendor credit note pending."""
        self.warehouse.reception_steps = "one_step"
        product = self._product("CR invoiced")
        product.purchase_method = "purchase"
        po = self._confirm_po(product, 6)
        line = po.order_line
        self._receive_partial_at_input(po, 2)
        bill = self.env["account.move"].browse(po.action_create_invoice()["res_id"])
        bill.invoice_date = bill.date
        bill.action_post()
        self.assertEqual(line.qty_invoiced, 6)
        line.button_cancel_remaining()
        self.assertEqual(line.product_qty, 2)
        self.assertEqual(line.qty_to_invoice, -4)

    def test_exchange_receipt_counted_and_not_cancelled(self):
        """Odoo 20 exchange: the return lowers the received quantity and the replacement raises it
        again; cancel remaining keeps the pending replacement receipt."""
        self.warehouse.reception_steps = "one_step"
        product = self._product("CR exchange")
        po = self._confirm_po(product, 10)
        line = po.order_line
        self._receive_full(po)
        return_picking = self._return(po, 1)
        self.assertEqual(line.qty_received, 9)
        exchange = self.env["stock.picking"].browse(return_picking.action_exchange()["res_id"])
        self.assertEqual(exchange.move_ids.purchase_line_id, line)

        line.button_cancel_remaining()

        self.assertNotEqual(exchange.state, "cancel", "cancel remaining cancelled the exchange receipt")
        self._validate(exchange)
        self.assertEqual(line.qty_received, 10)

    def test_line_increase_in_exchange_picking_is_cancelled(self):
        """A quantity added to the line after an exchange lands in the exchange picking: cancel remaining
        cancels it and keeps only the replacement."""
        self.warehouse.reception_steps = "one_step"
        product = self._product("CR exchange increase")
        po = self._confirm_po(product, 10)
        line = po.order_line
        self._receive_full(po)
        return_picking = self._return(po, 1)
        exchange = self.env["stock.picking"].browse(return_picking.action_exchange()["res_id"])
        replacement = exchange.move_ids
        line.product_qty = 15
        added = exchange.move_ids - replacement
        self.assertTrue(added, "core did not add the new quantity to the exchange picking")
        # in real use the quantity is added in a later transaction than the exchange
        self.env.cr.execute(
            "UPDATE stock_move SET create_date = create_date + interval '1 minute' WHERE id IN %s", [tuple(added.ids)]
        )
        added.invalidate_recordset(["create_date"])
        self.assertTrue(replacement._is_exchange_receipt())
        self.assertFalse(any(move._is_exchange_receipt() for move in added))

        line.button_cancel_remaining()

        self.assertEqual(line.product_qty, 10)
        open_moves = line.move_ids.filtered(lambda m: m.state not in ("done", "cancel"))
        self.assertEqual(open_moves, replacement)
        self.assertEqual(replacement.product_uom_qty, 1)

    def test_subcontracted_cancel_remaining_without_manufacturing_access(self):
        """A purchase manager without manufacturing access can cancel the remaining quantity of a
        subcontracted line with nothing received."""
        self.warehouse.reception_steps = "one_step"
        finished, _bom = self._subcontracted_product("CR subcontract purchase user")
        user = self.env["res.users"].create(
            {
                "name": "CR purchase manager",
                "login": "cr_purchase_manager",
                "company_id": self.env.company.id,
                "company_ids": [Command.set(self.env.company.ids)],
                "group_ids": [
                    Command.set(
                        [self.env.ref("purchase.group_purchase_manager").id, self.env.ref("stock.group_stock_user").id]
                    )
                ],
            }
        )
        self.assertFalse(user.has_group("mrp.group_mrp_user"))
        po = self._confirm_po(finished, 10)
        line = po.order_line
        production = self.env["mrp.production"].search([("product_id", "=", finished.id)])

        line.with_user(user).button_cancel_remaining()

        self.assertEqual(line.product_qty, 0)
        self.assertEqual(production.state, "cancel")

    def test_mto_cancelled_receipt_cancel_remaining(self):
        """Bought on order for a sale, with the receipt cancelled by hand: cancel remaining does not
        create a new receipt, as in 19."""
        if "sale_line_id" not in self.env["stock.move"]._fields:
            self.skipTest("sale_stock is not installed")
        self.warehouse.reception_steps = "one_step"
        self.warehouse.delivery_steps = "ship_only"
        mto_route = self.warehouse.mto_pull_id.route_id
        mto_route.active = True
        mto_route.product_selectable = True
        buy_route = self.warehouse.buy_pull_id.route_id
        buy_route.product_selectable = True
        product = self._product("CR MTO cancelled receipt")
        product.route_ids = [Command.link(mto_route.id), Command.link(buy_route.id)]
        product.seller_ids = [Command.create({"partner_id": self.partner.id, "price": 10.0})]
        sale_vals = {
            "partner_id": self.env["res.partner"].create({"name": "CR customer"}).id,
            "order_line": [Command.create({"product_id": product.id, "product_uom_qty": 5})],
        }
        # sale exception rules installed in the build must not block this confirmation
        if "ignore_exception" in self.env["sale.order"]._fields:
            sale_vals["ignore_exception"] = True
        self.env["sale.order"].create(sale_vals).action_confirm()
        line = self.env["purchase.order.line"].search([("product_id", "=", product.id)])
        po = line.order_id
        po.button_confirm()
        receipts = po.picking_ids
        receipts.action_cancel()

        line.button_cancel_remaining()

        self.assertEqual(line.product_qty, 0)
        self.assertEqual(po.picking_ids, receipts, "a new receipt was created")

    # ------------------------------------------------- question on a vendor return
    def _answer_return(self, return_picking, close):
        """Validate a vendor return as the user does and answer the question; returns the next action."""
        res = return_picking.button_validate()
        self.assertEqual(res["res_model"], "purchase.return.close")
        wizard = self.env["purchase.return.close"].with_context(**res["context"]).create({})
        return wizard.action_close() if close else wizard.action_keep()

    def test_return_close_and_keep(self):
        """Al validar una devolución al proveedor: Cerrar deja la compra en lo recibido, Dejar pendiente no la toca."""
        self.warehouse.reception_steps = "one_step"
        for close in (True, False):
            with self.subTest(close=close):
                product = self._product("CR question %s" % close)
                po = self._confirm_po(product, 10)
                line = po.order_line
                self._receive_full(po)
                self._answer_return(self._return(po, 3, validate=False), close)
                self.assertEqual(line.qty_received, 7)
                self.assertEqual(line.qty_returned, 3)
                self.assertEqual(line.product_qty, 7 if close else 10)
                self.assertEqual(line.receipt_status, "full" if close else "partial")

    def test_return_close_only_takes_returned_products(self):
        """Cerrar desde la devolución de un producto no toca lo pendiente de los otros productos."""
        self.warehouse.reception_steps = "one_step"
        product, other = self._product("CR close A"), self._product("CR close B")
        po = self.env["purchase.order"].create(
            {
                "partner_id": self.partner.id,
                "picking_type_id": self.warehouse.in_type_id.id,
                "order_line": [
                    Command.create({"product_id": p.id, "product_qty": 10, "price_unit": 10.0})
                    for p in (product, other)
                ],
            }
        )
        po.button_confirm()
        self._receive_partial_at_input(po, 6)
        receipt = po.picking_ids.filtered(lambda p: p.state == "done")
        return_picking = self.env["stock.picking"].browse(receipt.action_return()["res_id"])
        return_picking.move_ids.filtered(lambda m: m.product_id == product).product_uom_qty = 2
        return_picking.action_confirm()

        res = self._answer_return(return_picking, close=True)
        if isinstance(res, dict) and res.get("res_model") == "stock.zero.demand.confirmation":
            self.env[res["res_model"]].with_context(**res["context"]).create({}).action_confirm()

        line = po.order_line.filtered(lambda line: line.product_id == product)
        self.assertEqual(line.product_qty, 4)
        self.assertEqual((po.order_line - line).product_qty, 10, "El producto que no se devolvió sigue pendiente.")

    def test_return_close_with_return_backorder(self):
        """Cerrar con una devolución validada en parte (crea backorder) no se frena por ese backorder."""
        self.warehouse.reception_steps = "one_step"
        product = self._product("CR close backorder")
        po = self._confirm_po(product, 10)
        line = po.order_line
        self._receive_full(po)
        return_picking = self._return(po, 5, validate=False)
        return_picking.action_assign()
        return_picking.move_ids.quantity = 3
        return_picking.move_ids.picked = True

        res = self._answer_return(return_picking, close=True)
        self.assertEqual(res["res_model"], "stock.backorder.confirmation")
        self.env[res["res_model"]].with_context(**res["context"]).create({}).process()

        self.assertEqual(return_picking.state, "done")
        self.assertEqual(line.qty_returned, 3)
        self.assertEqual(line.product_qty, 7)
        backorder = return_picking.backorder_ids
        self.assertEqual(backorder.move_ids.product_uom_qty, 2, "Lo que falta devolver sigue pendiente de devolver.")
        self.assertEqual(len(po.picking_ids), 3, "Cerrar no crea recepciones ni devoluciones nuevas.")

        # al enviar lo que faltaba se vuelve a preguntar
        backorder.action_assign()
        backorder.move_ids.quantity = 2
        backorder.move_ids.picked = True
        self._answer_return(backorder, close=True)
        self.assertEqual(line.product_qty, 5)
        self._assert_no_vendor_pending(line)

    def test_return_close_skips_what_was_not_returned(self):
        """Un producto que queda sin preparar en la devolución («Sin backorder») no se cierra."""
        self.warehouse.reception_steps = "one_step"
        product, other = self._product("CR returned"), self._product("CR not returned")
        po = self.env["purchase.order"].create(
            {
                "partner_id": self.partner.id,
                "picking_type_id": self.warehouse.in_type_id.id,
                "order_line": [
                    Command.create({"product_id": p.id, "product_qty": 10, "price_unit": 10.0})
                    for p in (product, other)
                ],
            }
        )
        po.button_confirm()
        self._receive_partial_at_input(po, 6)
        return_picking = self._return(po, 2, validate=False)
        return_picking.action_assign()
        return_picking.move_ids.quantity = 2
        return_picking.move_ids.picked = False
        return_picking.move_ids.filtered(lambda m: m.product_id == product).picked = True

        res = self._answer_return(return_picking, close=True)
        self.assertEqual(res["res_model"], "stock.backorder.confirmation")
        self.env[res["res_model"]].with_context(**res["context"]).create({}).process_cancel_backorder()

        line = po.order_line.filtered(lambda line: line.product_id == product)
        other_line = po.order_line - line
        self.assertEqual(line.product_qty, 4)
        self.assertEqual(other_line.product_qty, 10)
        pending = other_line.move_ids.filtered(lambda m: m.state not in ("done", "cancel"))
        self.assertEqual(pending.product_uom_qty, 4, "Lo que faltaba recibir del otro producto sigue pendiente.")

    def test_keep_pending_explains_the_exchange(self):
        """Dejar pendiente deja escrito en la devolución y en la compra que se vuelve a recibir con Cambio."""
        self.warehouse.reception_steps = "one_step"
        user = self.env["res.users"].create(
            {
                "name": "CR keep user",
                "login": "cr_keep_user",
                "group_ids": [Command.set([self.env.ref("stock.group_stock_user").id])],
            }
        )
        po = self._confirm_po(self._product("CR keep note"), 10)
        self._receive_full(po)
        return_picking = self._return(po, 3, validate=False)
        pickings = po.picking_ids

        self._answer_return(return_picking.with_user(user), close=False)

        self.assertEqual(po.picking_ids, pickings)
        self.assertIn("Exchange", return_picking.message_ids[0].body)
        po_message = po.message_ids.filtered(lambda m: "Exchange" in (m.body or ""))
        self.assertEqual(len(po_message), 1)
        self.assertIn(f'data-oe-id="{return_picking.id}"', po_message.body)
        self.assertTrue(po_message.subtype_id.internal)

        # el botón que nombra el mensaje está disponible y completa la compra
        self.assertFalse(return_picking.show_return)
        self._validate(self.env["stock.picking"].browse(return_picking.action_exchange()["res_id"]))
        self.assertEqual(po.order_line.qty_received, 10)
        self.assertEqual(po.order_line.receipt_status, "full")

    def test_qty_returned_follows_the_done_quantity(self):
        """Corregir la cantidad de una devolución hecha actualiza lo devuelto."""
        self.warehouse.reception_steps = "one_step"
        po = self._confirm_po(self._product("CR returned qty"), 10)
        line = po.order_line
        self._receive_full(po)
        return_picking = self._return(po, 3)
        self.assertEqual(line.qty_returned, 3)
        return_picking.action_toggle_is_locked()
        return_picking.move_ids.quantity = 2
        self.assertEqual(line.qty_returned, 2)

    def test_mass_cancel_skips_orders_with_open_returns(self):
        """La cancelación masiva saltea la compra con una devolución abierta y cancela las demás."""
        self.warehouse.reception_steps = "one_step"
        po_open = self._confirm_po(self._product("CR mass open"), 10)
        po_ok = self._confirm_po(self._product("CR mass ok"), 10)
        for po in (po_open, po_ok):
            self._receive_partial_at_input(po, 6)
        self._return(po_open, 2, validate=False)

        wizard = self.env["purchase.order.cancel.remaining"].with_context(active_ids=(po_open | po_ok).ids).create({})
        res = wizard.action_confirm()

        self.assertEqual(res["tag"], "display_notification")
        self.assertIn(po_open.name, res["params"]["message"])
        self.assertEqual(po_open.order_line.product_qty, 10)
        self.assertEqual(po_ok.order_line.product_qty, 6)

    def test_return_close_by_stock_user_on_locked_order(self):
        """Cerrar desde la devolución funciona para un usuario solo de Inventario y con la compra bloqueada."""
        self.warehouse.reception_steps = "one_step"
        user = self.env["res.users"].create(
            {
                "name": "CR stock user",
                "login": "cr_stock_user",
                "group_ids": [Command.set([self.env.ref("stock.group_stock_user").id])],
            }
        )
        po = self._confirm_po(self._product("CR stock user"), 10)
        line = po.order_line
        self._receive_full(po)
        return_picking = self._return(po, 3, validate=False)
        po.button_lock()

        self._answer_return(return_picking.with_user(user), close=True)

        self.assertEqual(return_picking.state, "done")
        self.assertEqual(line.product_qty, 7)

    def test_no_exchange_after_closing(self):
        """Una devolución que cerró la compra no ofrece Cambio: recibiría más de lo pedido."""
        self.warehouse.reception_steps = "one_step"
        po = self._confirm_po(self._product("CR no exchange"), 10)
        self._receive_full(po)
        return_picking = self._return(po, 3, validate=False)
        self._answer_return(return_picking, close=True)

        self.assertTrue(return_picking.purchase_return_closed)
        with self.assertRaises(UserError):
            return_picking.action_exchange()

    def test_dropship_return_asks_once(self):
        """Dropship: la devolución del cliente al proveedor pregunta una sola vez y cierra venta y compra."""
        if "stock_dropshipping" not in self.env["ir.module.module"]._installed() or "sale.return.close" not in self.env:
            self.skipTest("stock_dropshipping or sale_stock_ux is not installed")
        product = self._product("CR dropship")
        product.route_ids = [Command.link(self.env.ref("stock_dropshipping.route_drop_shipping").id)]
        product.seller_ids = [Command.create({"partner_id": self.partner.id, "price": 10.0})]
        sale_vals = {
            "partner_id": self.env["res.partner"].create({"name": "CR dropship customer"}).id,
            "order_line": [Command.create({"product_id": product.id, "product_uom_qty": 10})],
        }
        if "ignore_exception" in self.env["sale.order"]._fields:
            sale_vals["ignore_exception"] = True
        sale = self.env["sale.order"].create(sale_vals)
        sale.action_confirm()
        po = self.env["purchase.order.line"].search([("product_id", "=", product.id)]).order_id
        po.button_confirm()
        self._validate(po.picking_ids)
        return_picking = self.env["stock.picking"].browse(po.picking_ids.action_return()["res_id"])
        return_picking.move_ids.product_uom_qty = 3
        return_picking.action_confirm()

        res = return_picking.button_validate()
        wizard = self.env[res["res_model"]].with_context(**res["context"]).create({})
        res = wizard.action_close()

        self.assertNotIn(isinstance(res, dict) and res.get("res_model"), ("sale.return.close", "purchase.return.close"))
        self.assertEqual(return_picking.state, "done")
        self.assertEqual(po.order_line.product_qty, 7)
        self.assertEqual(sale.order_line.product_uom_qty, 7)

    def _mto_purchase(self, name):
        """Compra generada por una venta (MTO), recibida y con la entrega al cliente abierta."""
        self.warehouse.reception_steps = "one_step"
        self.warehouse.delivery_steps = "ship_only"
        mto_route = self.warehouse.mto_pull_id.route_id
        mto_route.active = True
        mto_route.product_selectable = True
        buy_route = self.warehouse.buy_pull_id.route_id
        buy_route.product_selectable = True
        product = self._product(name)
        product.route_ids = [Command.link(mto_route.id), Command.link(buy_route.id)]
        product.seller_ids = [Command.create({"partner_id": self.partner.id, "price": 10.0})]
        sale_vals = {
            "partner_id": self.env["res.partner"].create({"name": "CR MTO customer"}).id,
            "order_line": [Command.create({"product_id": product.id, "product_uom_qty": 10})],
        }
        if "ignore_exception" in self.env["sale.order"]._fields:
            sale_vals["ignore_exception"] = True
        sale = self.env["sale.order"].create(sale_vals)
        sale.action_confirm()
        po = self.env["purchase.order.line"].search([("product_id", "=", product.id)]).order_id
        po.button_confirm()
        self._receive_partial_at_input(po, 6)
        return sale, po

    def test_mto_return_does_not_offer_close(self):
        """MTO: si la compra todavía alimenta una entrega abierta, Cerrar no se ofrece ni se aplica."""
        if "sale_line_id" not in self.env["stock.move"]._fields:
            self.skipTest("sale_stock is not installed")
        sale, po = self._mto_purchase("CR MTO no close")
        line = po.order_line
        # the received goods are reserved for the customer delivery, as when it is done by hand
        sale.picking_ids.do_unreserve()
        return_picking = self._return(po, 2, validate=False)
        return_picking.action_assign()
        return_picking.move_ids.quantity = 2
        return_picking.move_ids.picked = True

        res = return_picking.button_validate()
        wizard = self.env["purchase.return.close"].with_context(**res["context"]).create({})
        self.assertIn(sale.picking_ids.name, wizard.feeding_delivery_names)

        wizard.action_close()
        self.assertEqual(return_picking.state, "done")
        self.assertEqual(line.product_qty, 10, "La compra queda pendiente: la entrega al cliente sigue abierta.")
        self.assertFalse(return_picking.purchase_return_closed)

    def test_lower_received_line_to_zero(self):
        """Bajar a 0 una línea recibida crea una devolución al proveedor: solo desde la pantalla, avisando."""
        self.warehouse.reception_steps = "one_step"
        po = self._confirm_po(self._product("CR lower to zero"), 10)
        line = po.order_line
        self._receive_full(po)

        with self.assertRaises(UserError):
            line.product_qty = 0
        with self.assertRaises(UserError):
            po.write({"order_line": [Command.update(line.id, {"product_qty": 0})]})

        # the screen shows the warning and lets it go on
        with self.assertLogs("odoo.tests.form.onchange", "WARNING"), Form(po) as po_form:
            with po_form.order_line.edit(0) as line_form:
                line_form.product_qty = 0
        self.assertEqual(line.product_qty, 0)
        to_vendor = po.picking_ids.filtered(lambda p: p.location_dest_id.usage == "supplier")
        self.assertTrue(to_vendor, "Odoo crea la devolución al proveedor, como en 20.")

    def test_write_zero_on_a_line_already_at_zero(self):
        """Repetir el 0 en una línea que ya está en 0 con algo recibido no devuelve nada: no da error."""
        self.warehouse.reception_steps = "one_step"
        po = self._confirm_po(self._product("CR zero again"), 10)
        line = po.order_line
        self._receive_full(po)
        line.write({"product_qty": 0, "confirm_vendor_return": True})
        self.assertEqual(line.qty_received, 10)
        pickings = po.picking_ids

        line.product_qty = 0
        po.write({"order_line": [Command.update(line.id, {"product_qty": 0})]})
        self.assertEqual(po.picking_ids, pickings)

    def test_mobile_line_form_confirms_the_vendor_return(self):
        """El form de la línea, el que se usa en el celular, también manda la confirmación."""
        arch = etree.fromstring(self.env["purchase.order"].get_view(view_type="form")["arch"])
        self.assertTrue(arch.xpath("//field[@name='order_line']/form//field[@name='confirm_vendor_return']"))
