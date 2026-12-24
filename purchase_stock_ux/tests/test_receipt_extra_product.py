from odoo import Command
from odoo.addons.purchase_stock.tests.common import PurchaseTestCommon


class TestReceiptExtraProduct(PurchaseTestCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({"name": "Extra Product Vendor"})
        cls.warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.env.company.id)], limit=1)
        cls.warehouse.reception_steps = "one_step"
        cls.ordered, cls.extra, cls.extra_priced = cls.env["product.product"].create(
            [
                {"name": "Ordered product", "type": "consu", "is_storable": True},
                {"name": "Extra product", "type": "consu", "is_storable": True},
                {
                    "name": "Extra product with vendor price",
                    "type": "consu",
                    "is_storable": True,
                    "purchase_method": "receive",
                    "seller_ids": [Command.create({"partner_id": cls.partner.id, "price": 15.0})],
                },
            ]
        )
        cls.po = cls.env["purchase.order"].create(
            {
                "partner_id": cls.partner.id,
                "picking_type_id": cls.warehouse.in_type_id.id,
                "order_line": [Command.create({"product_id": cls.ordered.id, "product_qty": 5, "price_unit": 10.0})],
            }
        )
        cls.po.button_confirm()

    def test_extra_product_gets_date_planned(self):
        """Products received out of the order get a planned date, so the vendor on-time rate can be computed."""
        receipt = self.po.picking_ids
        receipt.move_ids.write({"quantity": 5, "picked": True})
        for product in self.extra | self.extra_priced:
            move = self.env["stock.move"].create(
                {
                    "product_id": product.id,
                    "product_uom_qty": 3,
                    "picking_id": receipt.id,
                    "location_id": receipt.location_id.id,
                    "location_dest_id": receipt.location_dest_id.id,
                }
            )
            move.write({"quantity": 3, "picked": True})
        receipt.button_validate()
        self.assertEqual(receipt.state, "done")

        extra_lines = self.po.order_line.filtered(lambda x: x.product_id != self.ordered)
        self.assertEqual(extra_lines.product_id, self.extra | self.extra_priced)
        for line in extra_lines:
            self.assertEqual(line.product_qty, 0)
            self.assertEqual(line.qty_received, 3)
            self.assertTrue(line.date_planned)
        self.assertEqual(extra_lines.filtered(lambda x: x.product_id == self.extra_priced).price_unit, 15)
        self.partner.invalidate_recordset(["on_time_rate"])
        self.assertGreaterEqual(self.partner.on_time_rate, 0)

    def test_cancel_remaining_keeps_price_and_date(self):
        """Setting the quantity to 0 through cancel remaining does not recompute the line price nor its date."""
        line = self.po.order_line
        date_planned = line.date_planned
        line.button_cancel_remaining()
        self.assertEqual(line.product_qty, 0)
        self.assertEqual(line.price_unit, 10)
        self.assertEqual(line.date_planned, date_planned)
        self.assertEqual(line.move_ids.mapped("state"), ["cancel"])
