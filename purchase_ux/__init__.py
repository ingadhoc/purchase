##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
from odoo.tools.translate import TranslationImporter

from . import models
from . import wizards


def overwrite_extra_terms(env):
    """Force the terms of i18n_extra, and only those: Odoo keeps the ones already stored."""
    importer = TranslationImporter(env.cr, verbose=False)
    for lang, _name in env["res.lang"].get_installed():
        if lang.startswith("es"):
            importer.load_file("purchase_ux/i18n_extra/es.po", lang)
    importer.save(overwrite=True)


def post_init_hook(env):
    overwrite_extra_terms(env)
