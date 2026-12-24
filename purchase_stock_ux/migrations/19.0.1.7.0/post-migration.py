import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Set the order date on product lines saved without planned date, which block opening their vendor."""
    cr.execute(
        """
        UPDATE purchase_order_line pol
           SET date_planned = po.date_order
          FROM purchase_order po
         WHERE po.id = pol.order_id
           AND pol.date_planned IS NULL
           AND pol.product_id IS NOT NULL
           AND pol.display_type IS NULL
        """
    )
    _logger.info("Set planned date on %s purchase order lines", cr.rowcount)
