from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestTranslations(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.lang"]._activate_lang("es_419")
        # Same state as a database that had Spanish before this module was installed.
        modules = cls.env["ir.module.module"]
        modules.search([("name", "=", "purchase_accountant")])._update_translations("es_419", overwrite=True)
        modules.search([("name", "=", "purchase_accountant_ux")])._update_translations("es_419", overwrite=True)
        cls.env = cls.env(context=dict(cls.env.context, lang="es_419"))

    def test_menu_and_action(self):
        for xmlid in (
            "purchase_accountant.menu_purchase_order_line_accrual_bill_to_receives_action",
            "purchase_accountant.purchase_order_line_accrual_bill_to_receive_action",
        ):
            self.assertEqual(self.env.ref(xmlid).name, "Facturas a recibir")

    def test_settings(self):
        view = self.env.ref("purchase_accountant.res_config_settings_view_form")
        self.assertIn('string="Facturas a recibir"', view.arch_db)
        field = self.env["ir.model.fields"]._get("res.config.settings", "account_bills_to_receive_id")
        self.assertEqual(field.field_description, "Cuenta de facturas a recibir")

    def test_wizard_title(self):
        line = self.env["purchase.order.line"]
        action = line.with_context(accrual_type="bill_to_receive").action_open_accrual_wizard()
        self.assertEqual(action["name"], "Crear asiento de facturas a recibir")
