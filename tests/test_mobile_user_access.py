"""Settings > Mobile User Access (Client): roles, local user checks, Service proxy.

Offline: ``frappe`` is stubbed, ``requests.post`` is a test double.
"""
import importlib.util
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

import requests

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / 'netranext_client/netranext/apis/v1/mobile_user_access.py'


class Row(dict):
    __getattr__ = dict.get


class PermissionDenied(Exception):
    pass


def response(status, body):
    result = requests.Response()
    result.status_code = status
    result._content = json.dumps(body).encode() if not isinstance(body, bytes) else body
    return result


class MobileUserAccessClientTests(unittest.TestCase):
    def setUp(self):
        self.frappe = MagicMock()
        self.frappe._ = lambda message: message
        self.frappe.throw.side_effect = lambda message, *a, **k: (_ for _ in ()).throw(ValueError(message))
        self.frappe.only_for.side_effect = None
        self.frappe.session.user = 'admin@tenant-a'
        self.whitelisted = {}

        def whitelist(**options):
            def decorate(fn):
                self.whitelisted[fn.__name__] = options
                return fn
            return decorate
        self.frappe.whitelist = whitelist
        settings = self.frappe.get_single.return_value
        settings.get_password.return_value = 'token-a'
        settings.tenant_id = 'tenant-a'
        settings.central_server_url = 'https://hub.example/'
        self.users = {'person@a': Row(name='person@a', enabled=1, full_name='Person A'),
                      'off@a': Row(name='off@a', enabled=0, full_name='Off')}
        self.frappe.db.get_value.side_effect = lambda doctype, name, fields, as_dict=False: self.users.get(name)
        self.frappe.get_all.side_effect = lambda doctype, filters=None, fields=None: [
            self.users[name] for name in filters['name'][1] if name in self.users]
        modules = patch.dict(sys.modules, {
            'frappe': self.frappe,
            'netranext_client': types.SimpleNamespace(),
            'netranext_client.constants': types.SimpleNamespace(DEFAULT_CENTRAL_SERVER_URL='https://default.example')})
        modules.start()
        self.addCleanup(modules.stop)
        spec = importlib.util.spec_from_file_location('client_mobile_user_access', MODULE)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.service_data = {'tenant_id': 'tenant-a', 'configured': True, 'count': 5, 'used': 1,
                             'remaining': 4, 'over_limit': 0, 'tenant_status': 'Active',
                             'start_date': '2026-12-14', 'end_date': '2027-12-31',
                             'subscription_status': 'Active',
                             'users': [{'tenant_user': 'person@a', 'start_date': '2026-12-14',
                                        'end_date': '2027-12-31', 'active': True}]}
        post = patch.object(requests, 'post', side_effect=self.reply)
        self.post = post.start()
        self.addCleanup(post.stop)
        self.reply_with = None

    def reply(self, url, **kwargs):
        if self.reply_with is not None:
            return self.reply_with
        return response(200, {'message': {'status': 'success', 'message': 'ok', 'data': self.service_data}})

    def test_manager_roles_required_for_every_action(self):
        self.frappe.only_for.side_effect = PermissionDenied
        for call in (self.module.get_status, lambda: self.module.save_user('person@a'),
                     lambda: self.module.remove_user('person@a')):
            with self.assertRaises(PermissionDenied):
                call()
        self.post.assert_not_called()
        self.frappe.only_for.assert_called_with(('System Manager', 'NetraNext Admin'))

    def test_writes_are_post_only_and_not_guest(self):
        for name in ('save_user', 'remove_user'):
            self.assertEqual(self.whitelisted[name].get('methods'), ['POST'])
        for options in self.whitelisted.values():
            self.assertFalse(options.get('allow_guest'))

    def test_status_proxies_with_token_and_tenant(self):
        data = self.module.get_status()
        url = self.post.call_args.args[0]
        headers = self.post.call_args.kwargs['headers']
        self.assertEqual(url, 'https://hub.example/api/method/netranext.apis.v1.mobile_access.client_get_status')
        self.assertEqual((headers['X-NetraNext-Token'], headers['X-Tenant-ID']), ('token-a', 'tenant-a'))
        self.assertFalse(self.post.call_args.kwargs['allow_redirects'])
        self.assertEqual(data['users'][0]['full_name'], 'Person A')
        self.assertTrue(data['users'][0]['user_enabled'])

    def test_save_sends_local_user_and_never_a_tenant(self):
        self.module.save_user('person@a')
        payload = self.post.call_args.kwargs['json']
        self.assertEqual(payload['tenant_user'], 'person@a')
        self.assertEqual(payload['assigned_by'], 'admin@tenant-a')
        self.assertNotIn('tenant', payload)
        self.assertNotIn('tenant_id', payload)

    def test_only_existing_enabled_local_users(self):
        for user in ('', 'Administrator', 'Guest', 'missing@a', 'off@a'):
            with self.assertRaises(ValueError):
                self.module.save_user(user)
        self.post.assert_not_called()

    def test_dates_are_never_sent_by_the_client(self):
        # Start/End Date are Service-managed; the Client only selects users.
        self.module.save_user('person@a')
        self.assertEqual(set(self.post.call_args.kwargs['json']), {'tenant_user', 'assigned_by'})
        with self.assertRaises(TypeError):
            self.module.save_user('person@a', '2026-12-14', '2027-12-31')

    def test_status_shows_service_subscription_dates(self):
        data = self.module.get_status()
        self.assertEqual((data['start_date'], data['end_date']), ('2026-12-14', '2027-12-31'))
        self.assertEqual((data['users'][0]['start_date'], data['users'][0]['end_date']),
                         ('2026-12-14', '2027-12-31'))
        # A renewal on the Service is shown on the next load; nothing is cached locally.
        self.service_data['end_date'] = '2028-12-31'
        self.assertEqual(self.module.get_status()['end_date'], '2028-12-31')

    def test_service_limit_error_is_shown(self):
        self.reply_with = response(409, {'message': {'status': 'error', 'code': 'MOBILE_USER_LIMIT_REACHED',
                                                     'message': 'Mobile user limit reached (5 / 5 users used).'}})
        with self.assertRaisesRegex(ValueError, 'limit reached'):
            self.module.save_user('person@a')

    def test_unreachable_service_changes_nothing(self):
        self.post.side_effect = requests.ConnectionError('down')
        with self.assertRaisesRegex(ValueError, 'Could not reach'):
            self.module.get_status()

    def test_non_json_or_foreign_tenant_rejected(self):
        self.reply_with = response(502, b'<html>bad gateway</html>')
        with self.assertRaisesRegex(ValueError, 'unexpected response'):
            self.module.get_status()
        self.reply_with = None
        self.service_data['tenant_id'] = 'tenant-b'
        with self.assertRaisesRegex(ValueError, 'different tenant'):
            self.module.get_status()

    def test_requires_connected_settings(self):
        self.frappe.get_single.return_value.tenant_id = ''
        with self.assertRaisesRegex(ValueError, 'Tenant ID'):
            self.module.get_status()
        self.frappe.get_single.return_value.get_password.return_value = ''
        with self.assertRaisesRegex(ValueError, 'Integration Token'):
            self.module.get_status()
        self.post.assert_not_called()

    def test_remove_allows_user_deleted_locally(self):
        self.module.remove_user('gone@a')
        self.assertEqual(self.post.call_args.kwargs['json'], {'tenant_user': 'gone@a'})


    # -- TC-28 / TC-70: no assignments after expiry (Client side; the Service enforces too) --
    def test_tc28_expired_subscription_blocks_adding_before_calling_service(self):
        self.service_data.update(subscription_status='Expired', end_date='2026-12-13')
        with self.assertRaisesRegex(ValueError, 'expired on 2026-12-13'):
            self.module.save_user(self._new_user())
        called = [call.args[0].rsplit('.', 1)[-1] for call in self.post.call_args_list]
        self.assertEqual(called, ['client_get_status'])  # client_set_user never sent

    def test_tc28_not_configured_or_inactive_blocks_adding(self):
        for change in ({'configured': False}, {'subscription_status': 'Not Configured'}, {'tenant_status': 'Inactive'}):
            data = dict(self.service_data, **change)
            self.reply_with = response(200, {'message': {'status': 'success', 'data': data}})
            with self.assertRaises(ValueError):
                self.module.save_user(self._new_user())

    def test_tc28_reselecting_existing_user_is_not_blocked(self):
        self.service_data.update(subscription_status='Expired')
        self.module.save_user('person@a')  # already selected: forwarded, Service treats as no-op

    def _new_user(self):
        self.users['new@a'] = Row(name='new@a', enabled=1, full_name='New')
        return 'new@a'

    # -- TC-40: disabling a user on this site is pushed to the Service --
    def user_doc(self, name='person@a', enabled=0, changed=True, new=False):
        doc = MagicMock()
        doc.name, doc.enabled = name, enabled
        doc.is_new.return_value = new
        doc.has_value_changed.side_effect = lambda field: changed and field == 'enabled'
        return doc

    def run_after_commit(self):
        for call in self.frappe.db.after_commit.add.call_args_list:
            call.args[0]()

    def test_tc40_disable_and_enable_are_pushed_after_commit(self):
        self.module.on_user_update(self.user_doc(enabled=0))
        self.post.assert_not_called()  # only after the transaction commits
        self.run_after_commit()
        self.assertTrue(self.post.call_args.args[0].endswith('.client_set_user_state'))
        self.assertEqual(self.post.call_args.kwargs['json'], {'tenant_user': 'person@a', 'enabled': 0})
        self.frappe.db.after_commit.add.reset_mock()
        self.module.on_user_update(self.user_doc(enabled=1))
        self.run_after_commit()
        self.assertEqual(self.post.call_args.kwargs['json'], {'tenant_user': 'person@a', 'enabled': 1})

    def test_tc40_unrelated_user_saves_and_reserved_users_are_ignored(self):
        for doc in (self.user_doc(changed=False), self.user_doc(new=True), self.user_doc(name='Administrator')):
            self.module.on_user_update(doc)
        self.frappe.db.after_commit.add.assert_not_called()

    def test_tc40_deleted_user_is_pushed_as_disabled(self):
        self.module.on_user_trash(self.user_doc())
        self.run_after_commit()
        self.assertEqual(self.post.call_args.kwargs['json'], {'tenant_user': 'person@a', 'enabled': 0})

    def test_tc40_service_failure_never_blocks_the_user_change(self):
        self.post.side_effect = requests.ConnectionError('down')
        self.module.on_user_update(self.user_doc())
        self.run_after_commit()  # no exception
        self.frappe.log_error.assert_called()

    def test_tc40_user_hooks_registered(self):
        hooks = (ROOT / 'netranext_client/hooks.py').read_text()
        self.assertIn('"on_update": "netranext_client.netranext.apis.v1.mobile_user_access.on_user_update"', hooks)
        self.assertIn('"on_trash": "netranext_client.netranext.apis.v1.mobile_user_access.on_user_trash"', hooks)


class SettingsPanelSourceTests(unittest.TestCase):
    """TC-70: the expired state is explicit and blocks adding (static checks of the desk script)."""

    def setUp(self):
        self.js = (ROOT / 'netranext_client/netranext/doctype/netranext_settings/netranext_settings.js').read_text()

    def test_expired_banner_and_disabled_add(self):
        self.assertIn("status === 'Expired'", self.js)
        self.assertIn('Subscription expired', self.js)
        self.assertIn("status !== 'Expired'", self.js)  # part of can_add
        self.assertIn("if (can_add) this.add(frm, data)", self.js)

    def test_dates_stay_read_only_and_status_refreshes(self):
        self.assertIn("fieldname: 'start_date', fieldtype: 'Date', label: __('Start Date'), read_only: 1", self.js)
        self.assertIn("fieldname: 'end_date', fieldtype: 'Date', label: __('End Date'), read_only: 1", self.js)
        self.assertIn('visibilitychange', self.js)


if __name__ == '__main__':
    unittest.main()
