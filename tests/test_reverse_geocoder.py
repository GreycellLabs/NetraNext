"""Trip Details readable locations: reverse geocoder util + location fallbacks.

Run: python3 -m unittest discover -s tests -p test_reverse_geocoder.py
No bench, database or network required (frappe and requests are stubbed).
"""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1] / 'netranext_client' / 'netranext'


def load(name, path):
	spec = importlib.util.spec_from_file_location(name, path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


class FakeCache:
	def __init__(self):
		self.store = {}

	def get_value(self, key):
		return self.store.get(key)

	def set_value(self, key, value, expires_in_sec=None):
		self.store[key] = value


NOMINATIM_OK = {
	'name': 'Central Mall',
	'display_name': 'Central Mall, SG Highway, Bodakdev, Ahmedabad, Gujarat, India',
	'address': {
		'shop': 'Central Mall',
		'road': 'SG Highway',
		'suburb': 'Bodakdev',
		'city': 'Ahmedabad',
		'state': 'Gujarat',
	},
}


class ReverseGeocoderTests(unittest.TestCase):
	def setUp(self):
		self.frappe = MagicMock()
		self.frappe.whitelist.side_effect = lambda **kw: lambda fn: fn
		self.cache = FakeCache()
		self.frappe.cache.return_value = self.cache
		self.requests = MagicMock()
		self.modules = patch.dict(sys.modules, {'frappe': self.frappe, 'requests': self.requests})
		self.modules.start()
		self.geo = load('geocoder_under_test', ROOT / 'utils' / 'geocoder.py')

	def tearDown(self):
		self.modules.stop()

	def respond(self, status=200, payload=None, exc=None):
		if exc:
			self.requests.get.side_effect = exc
			return
		response = MagicMock(status_code=status)
		response.json.return_value = payload
		self.requests.get.side_effect = None
		self.requests.get.return_value = response

	def test_parse_coordinates(self):
		self.assertEqual(self.geo.parse_coordinates('23.0225, 72.5714'), (23.0225, 72.5714))
		self.assertEqual(self.geo.parse_coordinates(' -33.86,151.2 '), (-33.86, 151.2))
		for text in ('SG Highway, Ahmedabad', '', None, 'N/A', '123.4, 10', '0, 0'):
			self.assertIsNone(self.geo.parse_coordinates(text), text)

	def test_format_prefers_landmark_road_area_city(self):
		self.assertEqual(self.geo.format_address(NOMINATIM_OK), 'Central Mall, SG Highway, Bodakdev, Ahmedabad')

	def test_format_falls_back_to_display_name(self):
		data = {'display_name': 'A, B, C, D', 'address': {}}
		self.assertEqual(self.geo.format_address(data), 'A, B, C')
		self.assertIsNone(self.geo.format_address({}))

	def test_result_is_cached_per_coordinate(self):
		self.respond(payload=NOMINATIM_OK)
		first = self.geo.reverse_geocode('23.0225', '72.5714')
		second = self.geo.reverse_geocode(23.022500001, 72.5714)
		self.assertEqual(first, 'Central Mall, SG Highway, Bodakdev, Ahmedabad')
		self.assertEqual(second, first)
		self.assertEqual(self.requests.get.call_count, 1)
		self.assertIn('User-Agent', self.requests.get.call_args.kwargs['headers'])

	def test_failures_return_none_and_are_not_retried_immediately(self):
		self.respond(exc=Exception('network down'))
		self.assertIsNone(self.geo.reverse_geocode(23.0225, 72.5714))
		self.assertIsNone(self.geo.reverse_geocode(23.0225, 72.5714))
		self.assertEqual(self.requests.get.call_count, 1)

		self.respond(status=429, payload=None)
		self.assertIsNone(self.geo.reverse_geocode(10.5, 20.5))

	def test_transient_failure_is_short_lived_and_recovers(self):
		self.respond(status=503, payload=None)
		self.assertIsNone(self.geo.reverse_geocode(23.0225, 72.5714))
		self.assertEqual(self.cache.store['netranext:reverse_geocode:23.02250,72.57140'], self.geo._ERROR)
		# Provider back: once the short error entry expires the lookup succeeds.
		self.cache.store.clear()
		self.respond(payload=NOMINATIM_OK)
		self.assertEqual(self.geo.reverse_geocode(23.0225, 72.5714), 'Central Mall, SG Highway, Bodakdev, Ahmedabad')

	def test_error_and_no_address_use_different_ttls(self):
		ttls = {}
		original = self.cache.set_value
		self.cache.set_value = lambda k, v, expires_in_sec=None: (ttls.__setitem__(v, expires_in_sec), original(k, v))
		self.respond(exc=Exception('timeout'))
		self.geo.reverse_geocode(1.5, 2.5)
		self.respond(payload={})  # 200 without any address: nothing exists there
		self.geo.reverse_geocode(3.5, 4.5)
		self.assertEqual(ttls[self.geo._ERROR], self.geo.ERROR_TTL_SEC)
		self.assertEqual(ttls[self.geo._MISS], self.geo.MISS_TTL_SEC)
		self.assertLess(self.geo.ERROR_TTL_SEC, self.geo.MISS_TTL_SEC)

	def test_invalid_input_never_calls_provider(self):
		for lat, lng in ((None, None), ('abc', '1'), (95, 10), (0, 0)):
			self.assertIsNone(self.geo.get_address(lat, lng))
		self.requests.get.assert_not_called()


class TripDetailsLocationTests(unittest.TestCase):
	def setUp(self):
		self.frappe = MagicMock()
		self.frappe.whitelist.side_effect = lambda **kw: lambda fn: fn
		perms = types.ModuleType('trip_permissions')
		perms.scoped_filters = MagicMock()
		perms.check_trip_read = MagicMock()
		self.modules = patch.dict(sys.modules, {
			'frappe': self.frappe,
			'netranext_client': types.ModuleType('netranext_client'),
			'netranext_client.netranext': types.ModuleType('netranext_client.netranext'),
			'netranext_client.netranext.utils': types.ModuleType('netranext_client.netranext.utils'),
			'netranext_client.netranext.utils.trip_permissions': perms,
		})
		self.modules.start()
		self.page = load(
			'trip_details_under_test',
			ROOT / 'page' / 'netranext_trip_details' / 'netranext_trip_details.py',
		)

	def tearDown(self):
		self.modules.stop()

	def test_gps_point_text(self):
		f = self.page._gps_point_text
		self.assertEqual(f({'latitude': 23.1, 'longitude': 72.5}), '23.1, 72.5')
		self.assertEqual(f({'lat': 23.1, 'lon': 72.5}), '23.1, 72.5')
		self.assertEqual(f([23.1, 72.5]), '23.1, 72.5')
		self.assertIsNone(f({'latitude': 23.1}))
		self.assertIsNone(f(None))


if __name__ == '__main__':
	unittest.main()
