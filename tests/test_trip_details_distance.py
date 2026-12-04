"""Trip Details summary distance = GPS route distance, never the odometer difference.

Run: python3 -m unittest discover -s tests -p test_trip_details_distance.py
No bench or database required (frappe is stubbed). The cross-check against the
Service bench's get_trip_statistics is skipped when NetraNext-service is absent.
"""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1] / 'netranext_client' / 'netranext'
HUB_GPS = Path(__file__).resolve().parents[2] / 'NetraNext-service' / 'netranext' / 'utils' / 'gps_optimizer.py'

POINTS = [
	{'latitude': 23.0225, 'longitude': 72.5714, 'timestamp': '2026-12-01T09:00:00Z'},
	{'latitude': 23.0300, 'longitude': 72.5800, 'timestamp': '2026-12-01T09:05:00Z'},
	{'latitude': 23.0450, 'longitude': 72.5900, 'timestamp': '2026-12-01T09:10:00Z'},
	{'latitude': 23.0700, 'longitude': 72.6000, 'timestamp': '2026-12-01T09:20:00Z'},
]


def load(name, path):
	spec = importlib.util.spec_from_file_location(name, path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


class TripDetailsGpsDistanceTests(unittest.TestCase):
	def setUp(self):
		frappe = MagicMock()
		frappe.whitelist.side_effect = lambda **kw: lambda fn: fn
		perms = types.ModuleType('trip_permissions')
		perms.scoped_filters = MagicMock()
		perms.check_trip_read = MagicMock()
		movement = load('movement_validation_under_test', ROOT / 'utils' / 'movement_validation.py')
		self.modules = patch.dict(sys.modules, {
			'frappe': frappe,
			'netranext_client': types.ModuleType('netranext_client'),
			'netranext_client.netranext': types.ModuleType('netranext_client.netranext'),
			'netranext_client.netranext.utils': types.ModuleType('netranext_client.netranext.utils'),
			'netranext_client.netranext.utils.trip_permissions': perms,
			'netranext_client.netranext.utils.movement_validation': movement,
		})
		self.modules.start()
		self.page = load('trip_details_distance_under_test',
			ROOT / 'page' / 'netranext_trip_details' / 'netranext_trip_details.py')

	def tearDown(self):
		self.modules.stop()

	def test_without_odometer_reuses_stored_gps_distance(self):
		# distance_km already IS the Service bench GPS distance - no recalculation
		self.assertEqual(self.page._gps_distance_km(5.67, POINTS, False), 5.67)
		self.assertEqual(self.page._gps_distance_km(None, [], False), 0.0)

	def test_with_odometer_ignores_odometer_overwritten_distance(self):
		# distance_km was overwritten with the odometer difference (e.g. 120 km)
		gps = self.page._gps_distance_km(120.0, POINTS, True)
		self.assertNotEqual(gps, 120.0)
		self.assertGreater(gps, 0)

	@unittest.skipUnless(HUB_GPS.exists(), 'NetraNext-service checkout not present')
	def test_matches_service_bench_gps_statistics(self):
		hub = load('hub_gps_optimizer_under_test', HUB_GPS)
		expected = hub.get_trip_statistics(POINTS)['distance_km']
		self.assertEqual(self.page._gps_distance_km(120.0, POINTS, True), expected)

	def test_point_shapes_and_bad_points(self):
		mixed = [[23.0225, 72.5714], {'lat': 23.03, 'lng': 72.58}, {'latitude': None}, 'junk']
		self.assertGreater(self.page._gps_distance_km(9.0, mixed, True), 0)
		self.assertEqual(self.page._gps_distance_km(9.0, [], True), 0.0)
		self.assertEqual(self.page._gps_distance_km(9.0, POINTS[:1], True), 0.0)

	def test_gps_point_text_unchanged(self):
		f = self.page._gps_point_text
		self.assertEqual(f({'latitude': 23.1, 'longitude': 72.5}), '23.1, 72.5')
		self.assertEqual(f([23.1, 72.5]), '23.1, 72.5')
		self.assertIsNone(f({'latitude': 23.1}))
		self.assertIsNone(f(None))


if __name__ == '__main__':
	unittest.main()
