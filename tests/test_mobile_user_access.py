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


if __name__ == '__main__':
    unittest.main()
