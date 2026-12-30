##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
import runpy

from odoo import Command
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools import file_path


@tagged("post_install", "-at_install")
class TestCreateBill(AccountTestInvoicingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.vendor = cls.env["res.partner"].create({"name": "Test Vendor"})
        # Services keep qty_received manual even when purchase_stock is installed
        cls.product_a, cls.product_b, cls.product_c = cls.env["product.product"].create(
            [
                {"name": name, "type": "service", "purchase_method": "purchase"}
                for name in ("Product A", "Product B", "Product C")
            ]
        )
        cls.product_received = cls.env["product.product"].create(
            {"name": "Received Product", "type": "service", "purchase_method": "receive"}
        )

    def _create_po(self, lines):
        po = self.env["purchase.order"].create(
            {
                "partner_id": self.vendor.id,
                "order_line": [
                    Command.create({"product_id": product.id, "product_qty": qty, "price_unit": 100})
                    for product, qty in lines
                ],
            }
        )
        po.button_confirm()
        return po

    def _create_bill(self, po):
        return self.env["account.move"].browse(po.action_create_invoice()["res_id"])

    def _product_lines(self, bill):
        return bill.invoice_line_ids.filtered(lambda aml: aml.display_type == "product")

    def test_second_bill_skips_fully_billed_lines(self):
        """Lines billed on a previous bill must not come back with quantity 0."""
        po = self._create_po([(self.product_a, 2), (self.product_b, 6), (self.product_c, 4)])
        first_bill = self._create_bill(po)
        self._product_lines(first_bill).filtered(lambda aml: aml.product_id != self.product_a).unlink()

        second_bill = self._create_bill(po)
        lines = self._product_lines(second_bill)
        self.assertEqual(lines.product_id, self.product_b | self.product_c)
        self.assertEqual(sorted(lines.mapped("quantity")), [4.0, 6.0])

    def test_second_bill_keeps_partially_billed_line(self):
        """A line billed only in part still has something pending: it stays, even at quantity 0."""
        po = self._create_po([(self.product_received, 10)])
        po.order_line.qty_received = 5
        first_bill = self._create_bill(po)
        self.assertEqual(self._product_lines(first_bill).quantity, 5.0)

        second_bill = self._create_bill(po)
        line = self._product_lines(second_bill)
        self.assertEqual(line.purchase_line_id, po.order_line)
        self.assertEqual(line.quantity, 0.0)

    def test_bill_keeps_not_received_line(self):
        """Billing before receiving keeps the zero-quantity line linked to the order."""
        po = self._create_po([(self.product_received, 10)])

        bill = self._create_bill(po)
        line = self._product_lines(bill)
        self.assertEqual(line.purchase_line_id, po.order_line)
        self.assertEqual(line.quantity, 0.0)

    def _create_three_digits_po(self):
        self.env.ref("uom.decimal_product_uom").digits = 3
        po = self._create_po([(self.product_received, 1)])
        po.order_line.qty_received = 0.795
        return po

    def test_bill_keeps_product_unit_digits(self):
        """The quantity to bill follows the Product Unit precision, not the default 2 digits."""
        po = self._create_three_digits_po()
        self.assertEqual(po.order_line.qty_to_invoice, 0.795)

        bill = self._create_bill(po)
        self.assertEqual(self._product_lines(bill).quantity, 0.795)
        self.assertEqual(po.order_line.qty_to_invoice, 0)

    def test_migration_recomputes_rounded_quantity(self):
        """Only the quantities saved with the 2 digits rounding are recomputed."""
        rounded = self._create_three_digits_po().order_line
        hidden = self._create_three_digits_po().order_line
        hidden.qty_received = 0.004
        other = self._create_three_digits_po().order_line
        closed_po = self._create_three_digits_po()
        closed = closed_po.order_line
        self._product_lines(self._create_bill(closed_po)).quantity = 0.791
        self.assertEqual(closed.qty_to_invoice, 0.004)
        self.env.flush_all()
        self.env.cr.execute("UPDATE purchase_order_line SET qty_to_invoice = 0.80 WHERE id = %s", [rounded.id])
        self.env.cr.execute(
            "UPDATE purchase_order_line SET qty_to_invoice = 0, invoice_status = 'no' WHERE id IN %s",
            [(hidden | closed)._ids],
        )
        self.env.cr.execute("UPDATE purchase_order_line SET qty_to_invoice = 0.5 WHERE id = %s", [other.id])
        self.env.invalidate_all()

        path = file_path("purchase_ux/migrations/19.0.1.14.0/end-migration.py")
        runpy.run_path(path)["migrate"](self.env.cr, "19.0.1.13.0")
        self.env.invalidate_all()
        self.assertEqual(rounded.qty_to_invoice, 0.795)
        self.assertEqual(hidden.qty_to_invoice, 0.004)
        self.assertEqual(hidden.invoice_status, "to invoice")
        self.assertEqual(other.qty_to_invoice, 0.5)
        self.assertEqual(closed.qty_to_invoice, 0)
        self.assertEqual(closed.invoice_status, "no")

    def test_view_bills_of_inactive_branch(self):
        """The bills button warns about bills of a branch that is not active, instead of failing."""
        main = self.env.company
        branch = self.env["res.company"].create(
            {"name": "Inactive Branch", "parent_id": main.id, "country_id": main.country_id.id}
        )
        self.env.user.company_ids |= branch
        po = self._create_po([(self.product_a, 1)])
        bill = self._create_bill(po)
        bill.with_context(allowed_company_ids=(main | branch).ids).company_id = branch

        with self.assertRaisesRegex(UserError, "Inactive Branch"):
            po.with_context(allowed_company_ids=main.ids).action_view_invoice()

        action = po.with_context(allowed_company_ids=(main | branch).ids).action_view_invoice()
        self.assertEqual(action["res_id"], bill.id)

    def test_view_bills_without_access(self):
        """Bills hidden for another reason get a generic warning that names no company."""
        main = self.env.company
        po = self._create_po([(self.product_a, 1)])
        bill = self._create_bill(po)
        generic = "You don't have access to the vendor bills of this order."

        # Hidden by a read restriction while its company is active
        rule = self.env["ir.access"].create(
            {
                "name": "Hide the test bill",
                "model_id": self.env["ir.model"]._get_id("account.move"),
                "operation": "r",
                "domain": f"[('id', '!=', {bill.id})]",
            }
        )
        with self.assertRaises(UserError) as error:
            po.with_context(allowed_company_ids=main.ids).action_view_invoice()
        self.assertEqual(str(error.exception), generic)
        rule.unlink()

        # In a branch the user has no access to
        restricted = self.env["res.company"].create(
            {"name": "Restricted Branch", "parent_id": main.id, "country_id": main.country_id.id}
        )
        bill.sudo().company_id = restricted
        # Creating a company gives the current user access to it
        self.env.user.company_ids -= restricted
        with self.assertRaises(UserError) as error:
            po.with_context(allowed_company_ids=main.ids).action_view_invoice()
        self.assertEqual(str(error.exception), generic)
