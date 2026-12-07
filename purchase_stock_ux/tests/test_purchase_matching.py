##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
from odoo import Command, fields
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.tests import Form, tagged


@tagged("post_install", "-at_install")
class TestPurchaseMatchingReturns(AccountTestInvoicingCommon):
    """Lines offered by the purchase matching action when part of the receipt was returned."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.vendor = cls.env["res.partner"].create({"name": "Test Vendor Matching Returns"})
        cls.warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.env.company.id)], limit=1)
        cls.warehouse.reception_steps = "one_step"

    def _line(self, purchase_method, ordered=10.0):
        product = self.env["product.product"].create(
            {
                "name": "Test Storable %s" % purchase_method,
                "type": "consu",
                "is_storable": True,
                "purchase_method": purchase_method,
            }
        )
        purchase = self.env["purchase.order"].create(
            {
                "partner_id": self.vendor.id,
                "picking_type_id": self.warehouse.in_type_id.id,
                "order_line": [Command.create({"product_id": product.id, "product_qty": ordered, "price_unit": 10.0})],
            }
        )
        purchase.button_confirm()
        return purchase.order_line

    def _validate(self, picking, qty=None):
        picking.action_assign()
        for move in picking.move_ids.filtered(lambda m: m.state not in ("done", "cancel")):
            move.quantity = qty if qty is not None else move.product_uom_qty
            move.picked = True
        res = picking.button_validate()
        if isinstance(res, dict) and res.get("res_model") == "stock.backorder.confirmation":
            Form(self.env[res["res_model"]].with_context(**res["context"])).save().process()

    def _receive(self, line, qty=None):
        self._validate(line.order_id.picking_ids.filtered(lambda p: p.state not in ("done", "cancel")), qty)

    def _return(self, line, qty):
        receipt = line.order_id.picking_ids.filtered(lambda p: p.state == "done").sorted("id")[:1]
        wizard = (
            self.env["stock.return.picking"]
            .with_context(active_id=receipt.id, active_model="stock.picking", active_ids=receipt.ids)
            .create({})
        )
        for wizard_line in wizard.product_return_moves:
            wizard_line.quantity = qty
            wizard_line.to_refund = True
        action = wizard.action_create_returns()
        self._validate(self.env["stock.picking"].browse(action["res_id"]))

    def _bill(self, line, quantity, move_type="in_invoice"):
        self.env["account.move"].create(
            {
                "move_type": move_type,
                "partner_id": self.vendor.id,
                "invoice_date": fields.Date.today(),
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": line.product_id.id,
                            "quantity": quantity,
                            "price_unit": 10.0,
                            "purchase_line_id": line.id,
                            "tax_ids": False,
                        }
                    )
                ],
            }
        ).action_post()

    def _offered(self, move_type="in_invoice"):
        move = self.env["account.move"].create({"move_type": move_type, "partner_id": self.vendor.id})
        action = move.action_purchase_matching()
        self.env.flush_all()  # the matching model is a SQL view read from the database
        return self.env["purchase.bill.line.match"].search(action["domain"]).pol_id

    def _returned_line(self, purchase_method):
        """10 ordered, 10 received, 2 returned to the vendor with refund."""
        line = self._line(purchase_method)
        self._receive(line)
        self._return(line, 2.0)
        self.assertEqual(line.qty_returned, 2.0)
        return line

    def test_bill_net_of_return_billed(self):
        """Billing what was ordered less what was returned closes the line for bills."""
        for purchase_method in ("purchase", "receive"):
            with self.subTest(purchase_method=purchase_method):
                line = self._returned_line(purchase_method)
                self._bill(line, 8.0)
                self.assertEqual(line.invoice_status, "invoiced")
                self.assertNotIn(line, self._offered())

    def test_bill_all_and_credit_note_for_return(self):
        """Billing everything and crediting the return also closes the line for bills."""
        for purchase_method in ("purchase", "receive"):
            with self.subTest(purchase_method=purchase_method):
                line = self._returned_line(purchase_method)
                self._bill(line, 10.0)
                self._bill(line, 2.0, move_type="in_refund")
                self.assertNotIn(line, self._offered())

    def test_refund_pending_from_return(self):
        """A billed return is offered on a credit note until it is credited."""
        for purchase_method in ("purchase", "receive"):
            with self.subTest(purchase_method=purchase_method):
                line = self._returned_line(purchase_method)
                self._bill(line, 10.0)
                self.assertNotIn(line, self._offered())
                self.assertIn(line, self._offered(move_type="in_refund"))
                self._bill(line, 2.0, move_type="in_refund")
                self.assertNotIn(line, self._offered(move_type="in_refund"))

    def test_bill_partial_receipt_without_return(self):
        """Without returns a partially received line is still offered until the ordered qty is billed."""
        line = self._line("receive")
        self._receive(line, 6.0)
        self._bill(line, 6.0)
        self.assertIn(line, self._offered())
