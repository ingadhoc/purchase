from odoo.addons.purchase_ux import overwrite_extra_terms
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestAccrualWizard(TransactionCase):
    def test_bills_to_receive_title(self):
        if self.env["ir.module.module"]._get("purchase_accountant").state != "installed":
            self.skipTest("purchase_accountant is not installed")
        self.env["res.lang"]._activate_lang("es_419")
        self.env["res.lang"]._activate_lang("pt_BR")
        lines = self.env["purchase.order.line"].with_context(accrual_type="bill_to_receive")
        title = lines.with_context(lang="es_419").action_open_accrual_wizard()["name"]
        self.assertEqual(title, "Crear asiento de facturas a recibir")
        # Other languages keep the translation of Odoo
        title = lines.with_context(lang="pt_BR").action_open_accrual_wizard()["name"]
        self.assertNotEqual(title, "Create Bills to Receive Entry")

    def test_overwrite_only_extra_terms(self):
        self.env["res.lang"]._activate_lang("es_419")
        accrual_type = self.env.ref("account.selection__account_accrued_orders_wizard__accrual_type__bill_to_receive")
        own_action = self.env.ref("purchase_ux.action_purchase_change_currency")
        accrual_type.update_field_translations("name", {"es_419": "Facturas por cobrar"})
        own_action.update_field_translations("name", {"es_419": "Customer label"})
        overwrite_extra_terms(self.env)
        self.assertEqual(accrual_type.with_context(lang="es_419").name, "Facturas a recibir")
        self.assertEqual(own_action.with_context(lang="es_419").name, "Customer label")
