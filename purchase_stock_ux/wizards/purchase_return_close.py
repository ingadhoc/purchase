##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
from odoo import fields, models


class PurchaseReturnClose(models.TransientModel):
    _name = "purchase.return.close"
    _description = "Close the purchase on a vendor return"

    picking_ids = fields.Many2many("stock.picking", required=True)
    purchase_order_ids = fields.Many2many("purchase.order", compute="_compute_purchase_order_ids")

    def _compute_purchase_order_ids(self):
        for wizard in self:
            wizard.purchase_order_ids = wizard.picking_ids._get_purchase_return_lines().order_id

    def action_close(self):
        return self.picking_ids.with_context(purchase_return_close=True).button_validate()

    def action_keep(self):
        return self.picking_ids.with_context(purchase_return_close=False).button_validate()
