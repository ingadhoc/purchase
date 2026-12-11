from lxml import etree
from odoo import Command
from odoo.addons.purchase_stock.tests.common import PurchaseTestCommon
from odoo.exceptions import AccessError
from odoo.tests import new_test_user


class TestCancelRemainingAccess(PurchaseTestCommon):
    """Purchase users cancel remaining quantities, except on locked orders (Purchase / Administrator)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.purchase_user = new_test_user(
            cls.env, login="cr_purchase_user", groups="purchase.group_purchase_user,stock.group_stock_user"
        )
        cls.purchase_manager = new_test_user(
            cls.env, login="cr_purchase_manager", groups="purchase.group_purchase_manager,stock.group_stock_user"
        )
        cls.partner = cls.env["res.partner"].create({"name": "Cancel Remaining Access Vendor"})
        cls.product = cls.env["product.product"].create(
            {"name": "Cancel Remaining Access", "type": "consu", "is_storable": True}
        )

    def _po_partially_received(self, qty=10, received=4):
        po = self.env["purchase.order"].create(
            {
                "partner_id": self.partner.id,
                "order_line": [Command.create({"product_id": self.product.id, "product_qty": qty, "price_unit": 10.0})],
            }
        )
        po.button_confirm()
        picking = po.picking_ids
        picking.move_ids.write({"quantity": received, "picked": True})
        res = picking.with_context(purchase_return_close=False).button_validate()
        self.env[res["res_model"]].with_context(**res["context"]).create({}).process()
        return po

    def _mass_cancel(self, user, orders):
        wizard = (
            self.env["purchase.order.cancel.remaining"]
            .with_user(user)
            .with_context(active_model="purchase.order", active_ids=orders.ids)
            .create({})
        )
        wizard.action_confirm()

    def _assert_cancelled(self, po, received=4):
        self.assertEqual(po.order_line.product_qty, received)
        self.assertFalse(po.picking_ids.filtered(lambda p: p.state not in ("done", "cancel")))

    def test_purchase_user_sees_line_button(self):
        po = self._po_partially_received()
        arch = po.with_user(self.purchase_user).get_views([(False, "form")])["views"]["form"]["arch"]
        self.assertTrue(etree.fromstring(arch).xpath("//button[@name='button_cancel_remaining']"))

    def test_purchase_user_cancels_line(self):
        po = self._po_partially_received()
        po.order_line.with_user(self.purchase_user).button_cancel_remaining()
        self._assert_cancelled(po)

    def test_purchase_user_mass_cancel(self):
        po = self._po_partially_received()
        self._mass_cancel(self.purchase_user, po)
        self._assert_cancelled(po)

    def test_purchase_user_cannot_cancel_on_locked_order(self):
        po = self._po_partially_received()
        po.button_lock()
        with self.assertRaises(AccessError):
            po.order_line.with_user(self.purchase_user).button_cancel_remaining()
        self.assertEqual(po.order_line.product_qty, 10)
        self.assertTrue(po.locked)

    def test_purchase_user_mass_cancel_with_locked_order(self):
        unlocked = self._po_partially_received()
        locked = self._po_partially_received()
        locked.button_lock()
        with self.assertRaisesRegex(AccessError, locked.name):
            self._mass_cancel(self.purchase_user, unlocked | locked)
        self.assertEqual(unlocked.order_line.product_qty, 10)
        self.assertEqual(locked.order_line.product_qty, 10)

    def test_purchase_manager_cancels_on_locked_order(self):
        po = self._po_partially_received()
        po.button_lock()
        po.order_line.with_user(self.purchase_manager).button_cancel_remaining()
        self._assert_cancelled(po)
        self.assertTrue(po.locked)
