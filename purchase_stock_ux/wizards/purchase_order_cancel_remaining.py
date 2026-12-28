from odoo import _, api, fields, models


class PurchaseOrderCancelRemaining(models.TransientModel):
    _name = "purchase.order.cancel.remaining"
    _description = "Purchase Order Cancel Remaining"

    purchase_order_line_ids = fields.Many2many(
        "purchase.order.line", required=True, default=lambda self: self.default_purchase_order_line_ids()
    )

    @api.model
    def default_purchase_order_line_ids(self):
        return self.env["purchase.order"].browse(self.env.context.get("active_ids", [])).mapped("order_line")

    def action_confirm(self):
        lines = self.purchase_order_line_ids.filtered(
            lambda x: x.receipt_status in ("pending", "partial") and x.product_id.type != "service"
        )
        # an order with open returns is skipped instead of stopping the others
        skipped = lines.filtered(lambda line: line._get_open_returns()).order_id
        (lines - skipped.order_line).with_context(cancel_from_order=True).button_cancel_remaining()
        if not skipped:
            return {"type": "ir.actions.act_window_close"}
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "warning",
                "sticky": True,
                "message": _(
                    "These orders have open returns and were not cancelled: %s",
                    ", ".join(skipped.mapped("name")),
                ),
                "next": {"type": "ir.actions.act_window_close"},
            },
        }
