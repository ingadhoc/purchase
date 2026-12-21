from odoo import Command
from odoo.addons.purchase_stock.tests.common import PurchaseTestCommon


class TestReturnToVendor(PurchaseTestCommon):
    """Returning the storage step of a two-step receipt to the vendor updates the purchase order."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({"name": "Return To Vendor"})
        cls.warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.env.company.id)], limit=1)
        cls.warehouse.reception_steps = "two_steps"
        cls.supplier_location = cls.env.ref("stock.stock_location_suppliers")
        cls.return_to_vendor_type = cls.env["stock.picking.type"].create(
            {
                "name": "Return to vendor",
                "code": "incoming",
                "sequence_code": "RTV",
                "warehouse_id": cls.warehouse.id,
                "default_location_src_id": cls.warehouse.lot_stock_id.id,
                "default_location_dest_id": cls.supplier_location.id,
            }
        )
        cls.product = cls.env["product.product"].create(
            {"name": "Return To Vendor Product", "type": "consu", "is_storable": True}
        )

    def _validate(self, picking):
        picking.action_assign()
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        picking.button_validate()

    def _receive_in_two_steps(self):
        po = self.env["purchase.order"].create(
            {
                "partner_id": self.partner.id,
                "picking_type_id": self.warehouse.in_type_id.id,
                "order_line": [Command.create({"product_id": self.product.id, "product_qty": 1, "price_unit": 10.0})],
            }
        )
        po.button_confirm()
        receipt = po.picking_ids
        self._validate(receipt)
        storage = receipt.move_ids.move_dest_ids.picking_id
        self._validate(storage)
        self.assertEqual(po.order_line.qty_received, 1)
        return po, storage

    def _return_all(self, picking):
        wizard = (
            self.env["stock.return.picking"]
            .with_context(active_id=picking.id, active_model="stock.picking", active_ids=picking.ids)
            .create({})
        )
        return_picking = self.env["stock.picking"].browse(wizard.action_create_returns_all()["res_id"])
        self._validate(return_picking)
        return return_picking

    def test_return_storage_to_vendor_updates_purchase(self):
        self.warehouse.store_type_id.return_picking_type_id = self.return_to_vendor_type
        po, storage = self._receive_in_two_steps()

        return_picking = self._return_all(storage)

        self.assertEqual(return_picking.location_dest_id, self.supplier_location)
        self.assertEqual(return_picking.move_ids.purchase_line_id, po.order_line)
        self.assertEqual(return_picking.partner_id, self.partner)
        self.assertEqual(po.order_line.qty_received, 0)
        self.assertEqual(po.order_line.qty_returned, 1)

    def test_return_storage_to_vendor_never_overcharges_a_line(self):
        self.warehouse.store_type_id.return_picking_type_id = self.return_to_vendor_type
        po = self.env["purchase.order"].create(
            {
                "partner_id": self.partner.id,
                "picking_type_id": self.warehouse.in_type_id.id,
                "order_line": [
                    Command.create({"product_id": self.product.id, "product_qty": 1, "price_unit": 10.0}),
                    Command.create({"product_id": self.product.id, "product_qty": 1, "price_unit": 12.0}),
                ],
            }
        )
        po.button_confirm()
        self._validate(po.picking_ids)
        storage = po.picking_ids.move_ids.move_dest_ids.picking_id
        self._validate(storage)

        self._return_all(storage)

        for line in po.order_line:
            self.assertGreaterEqual(line.qty_received, 0)
        self.assertIn(sum(po.order_line.mapped("qty_received")), (0, 2))

    def test_return_storage_to_input_keeps_purchase(self):
        self.warehouse.store_type_id.return_picking_type_id = False
        po, storage = self._receive_in_two_steps()

        return_picking = self._return_all(storage)

        self.assertEqual(return_picking.location_dest_id, self.warehouse.wh_input_stock_loc_id)
        self.assertFalse(return_picking.move_ids.purchase_line_id)
        self.assertEqual(po.order_line.qty_received, 1)
