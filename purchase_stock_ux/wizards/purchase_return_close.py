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
    sale_order_names = fields.Char(compute="_compute_purchase_order_ids")
    feeding_delivery_names = fields.Char(compute="_compute_purchase_order_ids")

    def _compute_purchase_order_ids(self):
        for wizard in self:
            lines = wizard.picking_ids._get_purchase_return_lines()
            wizard.purchase_order_ids = lines.order_id
            sale_names = []
            if "sale_line_id" in self.env["stock.move"]._fields:
                moves = wizard.picking_ids.move_ids.filtered(lambda m: m.purchase_line_id in lines)
                sale_names = moves.sale_line_id.order_id.mapped("name")
            wizard.sale_order_names = ", ".join(sale_names)
            wizard.feeding_delivery_names = ", ".join(lines._get_open_dest_moves().picking_id.mapped("name"))

    def _validate(self, close):
        ctx = {"purchase_return_close": close}
        # A dropship return also comes from the customer: the same answer is used for the sale, so it is asked
        # once (sale_return_close is the key sale_stock_ux reads). Only when every picking is a dropship, so a
        # customer return validated in the same batch still gets its own question.
        if all(picking.picking_type_code == "dropship" for picking in self.picking_ids):
            ctx["sale_return_close"] = close
        return self.picking_ids.with_context(**ctx).button_validate()

    def action_close(self):
        return self._validate(True)

    def action_keep(self):
        return self._validate(False)
