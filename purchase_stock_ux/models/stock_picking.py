##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
from odoo import _, models


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def _get_purchase_return_lines(self):
        """Purchase lines of the vendor returns in self still to validate, unless an Exchange already replaces them."""
        returns = self.filtered(lambda p: p.return_id and not p.return_ids.filtered(lambda r: r.state != "cancel"))
        lines = returns.move_ids.filtered(
            lambda m: m.state not in ("done", "cancel")
            and m.product_uom_qty
            and m.to_refund
            and m.purchase_line_id
            and m._is_purchase_return()
        ).purchase_line_id
        # cancel remaining is not available for kits: they stay pending
        return lines.filtered(lambda line: not line._is_kit())

    def _pre_action_done_hook(self):
        if "purchase_return_close" not in self.env.context and self._get_purchase_return_lines():
            return {
                "name": _("Vendor return"),
                "type": "ir.actions.act_window",
                "res_model": "purchase.return.close",
                "view_mode": "form",
                "target": "new",
                "context": dict(self.env.context, default_picking_ids=self.ids),
            }
        return super()._pre_action_done_hook()

    def _action_done(self):
        lines = self.env["purchase.order.line"]
        if self.env.context.get("purchase_return_close"):
            lines = self._get_purchase_return_lines()
        res = super()._action_done()
        # the backorder of the return being validated is not another open return. Whoever validates the
        # return can close the purchase, as on sales (locked order or a stock-only user included)
        lines.sudo().filtered(lambda line: line.receipt_status in ("pending", "partial")).with_context(
            skip_open_return_ids=(self | self.backorder_ids).ids
        ).button_cancel_remaining()
        return res
