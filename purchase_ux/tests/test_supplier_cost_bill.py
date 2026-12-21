##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
from odoo import Command, fields
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestSupplierCostBill(AccountTestInvoicingCommon):
    def test_update_supplier_price_shared_seller_from_bill(self):
        """The vendor bill updates a supplier price without company, not a new one."""
        vendor = self.env["res.partner"].create({"name": "Test Vendor Supplier Cost"})
        product = self.env["product.product"].create({"name": "Test Product Supplier Cost"})
        shared_seller = self.env["product.supplierinfo"].create(
            {
                "partner_id": vendor.id,
                "product_tmpl_id": product.product_tmpl_id.id,
                "price": 80.0,
                "currency_id": self.env.company.currency_id.id,
                "company_id": False,
            }
        )
        bill = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": vendor.id,
                "invoice_date": fields.Date.today(),
                "invoice_line_ids": [
                    Command.create({"product_id": product.id, "price_unit": 90.0, "tax_ids": False}),
                ],
            }
        )

        bill.update_prices_with_supplier_cost()

        sellers = self.env["product.supplierinfo"].search(
            [("partner_id", "=", vendor.id), ("product_tmpl_id", "=", product.product_tmpl_id.id)]
        )
        self.assertEqual(sellers, shared_seller)
        self.assertEqual(shared_seller.price, 90.0)
