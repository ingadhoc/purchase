##############################################################################
#
#    Copyright (C) 2015  ADHOC SA  (http://www.adhoc.com.ar)
#    All Rights Reserved.
#
#    This program is free software: you can redistribute it and/or modify
#    it under the terms of the GNU Affero General Public License as
#    published by the Free Software Foundation, either version 3 of the
#    License, or (at your option) any later version.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU Affero General Public License for more details.
#
#    You should have received a copy of the GNU Affero General Public License
#    along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
##############################################################################
{
    "name": "Purchase UX",
    "version": "20.0.1.2.1",
    "category": "Purchases",
    "sequence": 14,
    "summary": "Purchase order improvements: currency change, price updates, invoice controls and menu enhancements",
    "author": "ADHOC SA",
    "website": "www.adhoc.com.ar",
    "license": "AGPL-3",
    "images": [],
    "depends": [
        "purchase",
        "account_ux",
    ],
    "data": [
        "security/ir.access.csv",
        "data/ir_actions_report_data.xml",
        "wizards/purchase_change_currency_views.xml",
        "wizards/purchase_order_line_add_to_invoice_views.xml",
        "views/account_move_views.xml",
        "views/ir_ui_menu.xml",
        "views/purchase_order_views.xml",
        "views/purchase_line_views.xml",
        "views/product_template_views.xml",
        "views/product_supplierinfo_views.xml",
        "views/res_config_settings_views.xml",
        "views/purchase_bill_line_match_views.xml",
    ],
    "demo": [
        "demo/purchase_order_demo.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "purchase_ux/static/src/views/purchase_dashboard.xml",
            "purchase_ux/static/src/views/purchase_dashboard.scss",
            "purchase_ux/static/src/views/purchase_listview.xml",
        ],
    },
    "post_init_hook": "post_init_hook",
    "installable": True,
    "auto_install": False,
    "application": False,
}
