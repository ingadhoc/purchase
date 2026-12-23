from . import models


def post_init_hook(env):
    # On install, Odoo does not replace the terms that purchase_accountant already loaded.
    env["ir.module.module"].search([("name", "=", "purchase_accountant_ux")])._update_translations(overwrite=True)
