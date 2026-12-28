import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Recompute the quantity to bill of the lines where it was saved rounded to 2 digits.

    It runs at the end because other modules extend the compute. Only differences that the rounding
    explains are touched, whatever the control policy of the line is. Lines already billed with
    nothing left to bill are skipped, so closed orders are not reopened by a rounding remainder.
    """
    cr.execute(
        """
        SELECT pol.id
          FROM purchase_order_line pol
          JOIN purchase_order po ON po.id = pol.order_id
         WHERE po.state = 'purchase'
           AND pol.display_type IS NULL
           AND (COALESCE(pol.qty_to_invoice, 0) != 0 OR COALESCE(pol.qty_invoiced, 0) = 0)
           AND (
               ABS(COALESCE(pol.product_qty, 0) - COALESCE(pol.qty_invoiced, 0) - COALESCE(pol.qty_to_invoice, 0))
                   BETWEEN 0.000001 AND 0.005
               OR ABS(COALESCE(pol.qty_received, 0) - COALESCE(pol.qty_invoiced, 0) - COALESCE(pol.qty_to_invoice, 0))
                   BETWEEN 0.000001 AND 0.005
           )
        """
    )
    env = api.Environment(cr, SUPERUSER_ID, {})
    lines = env["purchase.order.line"].browse([line_id for (line_id,) in cr.fetchall()])
    env.add_to_compute(lines._fields["qty_to_invoice"], lines)
    lines.modified(["qty_invoiced", "qty_to_invoice"])
    env.flush_all()
    _logger.info("Recomputed the quantity to bill of %s purchase order lines", len(lines))
