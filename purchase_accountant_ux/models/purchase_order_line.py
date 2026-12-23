from odoo import models


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    def action_open_accrual_wizard(self):
        action = super().action_open_accrual_wizard()
        if self.env.context.get("accrual_type") == "bill_to_receive":
            # Python terms are only translated from the module that holds them.
            action["name"] = self.env._("Create Bills to Receive Entry")
        return action
