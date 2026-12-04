from odoo import Command
from odoo.addons.purchase_stock.tests.common import PurchaseTestCommon
from odoo.exceptions import AccessError
from odoo.tests import new_test_user


class TestCancelRemainingAccess(PurchaseTestCommon):
    """Cancelling remaining quantities requires Purchase / Administrator, from the line or in mass."""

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
        cls.mass_action = cls.env.ref("purchase_stock_ux.action_purchase_order_massive_cancel_wizard")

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
        res = picking.button_validate()
        self.env[res["res_model"]].with_context(**res["context"]).create({}).process()
        return po

    def _mass_cancel(self, user, po):
        wizard = (
            self.env["purchase.order.cancel.remaining"]
            .with_user(user)
            .with_context(active_model="purchase.order", active_ids=po.ids)
            .create({})
        )
        wizard.action_confirm()

    def _bound_action_ids(self, user):
        bindings = self.env["ir.actions.actions"].with_user(user).get_bindings("purchase.order")
        return [action["id"] for action in bindings.get("action", [])]

    def test_purchase_user_does_not_see_mass_action(self):
        self.assertNotIn(self.mass_action.id, self._bound_action_ids(self.purchase_user))
        self.assertIn(self.mass_action.id, self._bound_action_ids(self.purchase_manager))

    def test_purchase_user_cannot_mass_cancel(self):
        po = self._po_partially_received()
        with self.assertRaises(AccessError):
            self._mass_cancel(self.purchase_user, po)
        self.assertEqual(po.order_line.product_qty, 10)

    def test_purchase_user_cannot_cancel_line(self):
        po = self._po_partially_received()
        with self.assertRaises(AccessError):
            po.order_line.with_user(self.purchase_user).button_cancel_remaining()
        self.assertEqual(po.order_line.product_qty, 10)

    def test_purchase_manager_mass_cancel(self):
        po = self._po_partially_received()
        self._mass_cancel(self.purchase_manager, po)
        self.assertEqual(po.order_line.product_qty, 4)
        self.assertFalse(po.picking_ids.filtered(lambda p: p.state not in ("done", "cancel")))

    def test_purchase_manager_cancel_line(self):
        po = self._po_partially_received()
        po.order_line.with_user(self.purchase_manager).button_cancel_remaining()
        self.assertEqual(po.order_line.product_qty, 4)
        self.assertFalse(po.picking_ids.filtered(lambda p: p.state not in ("done", "cancel")))
