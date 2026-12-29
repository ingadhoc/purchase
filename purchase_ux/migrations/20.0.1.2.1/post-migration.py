from odoo import SUPERUSER_ID, api
from odoo.addons.purchase_ux import overwrite_extra_terms


def migrate(cr, version):
    overwrite_extra_terms(api.Environment(cr, SUPERUSER_ID, {}))
