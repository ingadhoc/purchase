##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
from odoo import _, fields, models
from odoo.exceptions import UserError


class StockPicking(models.Model):
    _inherit = "stock.picking"

    purchase_return_closed = fields.Boolean(
        copy=False, readonly=True, help="The purchase was closed when validating this vendor return."
    )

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
                "views": [(False, "form")],
                "target": "new",
                "context": dict(self.env.context, default_picking_ids=self.ids),
            }
        return super()._pre_action_done_hook()

    def _action_done(self):
        returns = self.filtered(lambda p: p._get_purchase_return_lines())
        # a line still feeding a delivery to the customer (MTO) is never closed: its delivery would lose its origin
        closable_lines = returns._get_purchase_return_lines()._filter_not_feeding_deliveries()
        res = super()._action_done()
        returns = returns.filtered(lambda p: p.state == "done")
        if self.env.context.get("purchase_return_close"):
            lines = (returns._get_done_purchase_return_lines() & closable_lines).filtered(
                lambda line: line.receipt_status in ("pending", "partial")
            )
            # the backorder of the return being validated is not another open return. Whoever validates the
            # return can close the purchase, as on sales (locked order or a stock-only user included)
            lines.sudo().with_context(skip_open_return_ids=(self | self.backorder_ids).ids).button_cancel_remaining()
            for picking in returns:
                if picking._get_done_purchase_return_lines() & lines:
                    picking.purchase_return_closed = True
        elif "purchase_return_close" in self.env.context:
            returns._post_purchase_keep_pending_message()
        return res

    def _get_done_purchase_return_lines(self):
        lines = self.move_ids.filtered(
            lambda m: m.state == "done" and m.to_refund and m.purchase_line_id and m._is_purchase_return()
        ).purchase_line_id
        return lines.filtered(lambda line: not line._is_kit())

    def _post_purchase_keep_pending_message(self):
        """Leave in the return and in the purchase how to receive again, as the question is not shown twice."""
        for picking in self:
            lines = picking._get_done_purchase_return_lines().filtered(
                lambda line: line.receipt_status in ("pending", "partial")
            )
            if not lines:
                continue
            picking.message_post(
                body=_(
                    "The purchase stays open for the returned products. To receive them again, use the Exchange "
                    "button of this return."
                )
            )
            # the warehouse user may have no access to the purchase
            for order in lines.sudo().order_id:
                order.message_post(
                    body=_(
                        "The products of the return %s stay pending. To receive them again, use the Exchange "
                        "button of that return.",
                        picking._get_html_link(),
                    )
                )

    def action_exchange(self):
        if self.purchase_return_closed:
            raise UserError(
                _(
                    "This return closed the purchase, so we keep what is left. To receive the products "
                    "again, increase the quantity on the purchase order."
                )
            )
        return super().action_exchange()
