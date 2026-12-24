from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestAccrualWizard(TransactionCase):
    def test_bills_to_receive_title(self):
        if self.env["ir.module.module"]._get("purchase_accountant").state != "installed":
            self.skipTest("purchase_accountant is not installed")
        self.env["res.lang"]._activate_lang("es_419")
        lines = self.env["purchase.order.line"].with_context(lang="es_419", accrual_type="bill_to_receive")
        self.assertEqual(lines.action_open_accrual_wizard()["name"], "Crear asiento de facturas a recibir")
