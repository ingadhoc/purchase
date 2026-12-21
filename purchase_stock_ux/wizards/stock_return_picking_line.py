##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
from odoo import models


# stock_return_picking.py is not imported, so this is the only active override
# pylint: disable=consider-merging-classes-inherited
class StockReturnPickingLine(models.TransientModel):
    _inherit = "stock.return.picking.line"

    def _prepare_move_default_values(self, new_picking):
        vals = super()._prepare_move_default_values(new_picking)
        # purchase_stock does this on stock.return.picking with the 17.0 signature, so it never runs in 18.0
        location_dest = self.env["stock.location"].browse(vals.get("location_dest_id"))
        if not vals.get("purchase_line_id") and not self.move_id.purchase_line_id and location_dest.usage == "supplier":
            purchase_line = self._get_returned_purchase_line()
            if purchase_line:
                vals.update(purchase_line_id=purchase_line.id, partner_id=purchase_line.order_id.partner_id.id)
        return vals

    def _get_returned_purchase_line(self):
        """Purchase line upstream of the returned move, only when there is exactly one."""
        moves = seen = self.move_id
        lines = self.env["purchase.order.line"]
        while moves:
            lines |= moves.purchase_line_id
            moves = moves.filtered(lambda m: not m.purchase_line_id).move_orig_ids - seen
            seen |= moves
        warehouse = self.move_id.warehouse_id or self.move_id.location_id.warehouse_id
        lines = lines.filtered(
            lambda line: line.product_id == self.product_id and line.order_id.picking_type_id.warehouse_id == warehouse
        )
        return lines if len(lines) == 1 else lines.browse()
