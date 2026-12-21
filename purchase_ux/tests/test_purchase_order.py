from odoo.addons.product.tests import common


class TestPurchaseOrder(common.ProductCommon):
    # keep running as admin, as ProductCommon did before 20.0
    _test_user_groups = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create(
            {
                "name": "Test Partner",
            }
        )

        cls.product = cls.env["product.product"].create(
            {
                "name": "Test Product",
                "standard_price": 50.0,
                "list_price": 100.0,
            }
        )

        cls.supplier_info = cls.env["product.supplierinfo"].create(
            {
                "partner_id": cls.partner.id,
                "product_tmpl_id": cls.product.product_tmpl_id.id,
                "price": 80.0,
                "currency_id": cls.env.company.currency_id.id,
                "company_id": cls.env.company.id,
            }
        )

        cls.purchase_order = cls.env["purchase.order"].create(
            {
                "partner_id": cls.partner.id,
                "internal_notes": "<p>Test internal notes</p>",
            }
        )
        cls.purchase_order_line = cls.env["purchase.order.line"].create(
            {
                "order_id": cls.purchase_order.id,
                "product_id": cls.product.id,
                "price_unit": 100.0,
            }
        )

    def test_update_prices(self):
        """Test that the purchase order prices are updated correctly from supplier prices."""

        self.purchase_order.update_prices()
        for line in self.purchase_order.order_line:
            self.assertEqual(
                line.price_unit,
                self.supplier_info.price,
                "The price should be updated.",
            )

    def test_update_supplier_price(self):
        """Test if supplier price is updated after purchase order."""
        self.purchase_order.update_prices_with_supplier_cost()

        supplier_info = self.env["product.supplierinfo"].search(
            [
                ("partner_id", "=", self.partner.id),
                ("product_tmpl_id", "=", self.product.product_tmpl_id.id),
            ]
        )
        self.assertTrue(supplier_info, "Supplier info should exit")
        self.assertEqual(supplier_info.price, 100.0, "Supplier price should be updated to 100.0")

    def _create_order_with_shared_seller(self, with_company_seller=False):
        product = self.env["product.product"].create({"name": "Shared Seller Product"})
        shared_seller = self.env["product.supplierinfo"].create(
            {
                "partner_id": self.partner.id,
                "product_tmpl_id": product.product_tmpl_id.id,
                "price": 80.0,
                "currency_id": self.env.company.currency_id.id,
                "company_id": False,
            }
        )
        # Adding a seller after the order would recompute the line price
        company_seller = shared_seller.browse()
        if with_company_seller:
            company_seller = shared_seller.copy({"company_id": self.env.company.id})
        order = self.env["purchase.order"].create(
            {
                "partner_id": self.partner.id,
                "order_line": [(0, 0, {"product_id": product.id, "price_unit": 90.0})],
            }
        )
        return product, shared_seller, company_seller, order

    def _get_sellers(self, product):
        return self.env["product.supplierinfo"].search(
            [
                ("partner_id", "=", self.partner.id),
                ("product_tmpl_id", "=", product.product_tmpl_id.id),
            ]
        )

    def test_update_supplier_price_shared_seller(self):
        """A supplier price without company is updated, not duplicated."""
        product, shared_seller, _company_seller, order = self._create_order_with_shared_seller()

        order.update_prices_with_supplier_cost()
        order.update_prices_with_supplier_cost()

        self.assertEqual(self._get_sellers(product), shared_seller)
        self.assertEqual(shared_seller.price, 90.0)
        self.assertFalse(shared_seller.company_id)

    def test_update_supplier_price_company_seller_first(self):
        """A supplier price of the order company wins over a shared one."""
        product, shared_seller, company_seller, order = self._create_order_with_shared_seller(with_company_seller=True)

        order.update_prices_with_supplier_cost()

        self.assertEqual(self._get_sellers(product), shared_seller | company_seller)
        self.assertEqual(company_seller.price, 90.0)
        self.assertEqual(shared_seller.price, 80.0)

    def test_internal_notes_in_invoice(self):
        """
        Test that internal notes are correctly transferred to the invoice.
        """
        invoice_vals = self.purchase_order._prepare_invoice()
        self.assertEqual(
            invoice_vals.get("internal_notes"),
            "<p>Test internal notes</p>",
            "Internal notes should be transferred to the invoice.",
        )

    def test_purchase_line_action_has_pivot(self):
        """The purchase lines menu offers a pivot view, as the sale lines one does."""
        action = self.env.ref("purchase_ux.action_purchase_line_tree")
        self.assertIn("pivot", action.view_mode)
        views = self.env["purchase.order.line"].get_views(action.views)["views"]
        self.assertIn("pivot", views)

    def test_purchase_line_action_opens_read_only_form(self):
        """The purchase lines menu opens form2, which cannot edit or delete lines of confirmed orders."""
        action = self.env.ref("purchase_ux.action_purchase_line_tree")
        form_view = dict((mode, view_id) for view_id, mode in action.views)["form"]
        self.assertEqual(form_view, self.env.ref("purchase.purchase_order_line_form2").id)
        arch = self.env["purchase.order.line"].get_views([(form_view, "form")])["views"]["form"]["arch"]
        self.assertIn('edit="false"', arch)
        self.assertIn('delete="false"', arch)

    def test_default_purchase_line_form_is_read_only(self):
        """The default line form of 20.0, opened from any other path, cannot edit or delete lines either."""
        default_form = self.env["ir.ui.view"].default_view("purchase.order.line", "form")
        arch = self.env["purchase.order.line"].get_views([(default_form, "form")])["views"]["form"]["arch"]
        self.assertIn('edit="false"', arch)
        self.assertIn('delete="false"', arch)
