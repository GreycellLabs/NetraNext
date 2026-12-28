"""
Reverse geocoding for tenant desk pages.

Journey start/end locations fall back to raw "lat, lng" strings when the app
did not send an address (hub journey sync, attendance-based trips). This
module turns such coordinates into a short human-readable address using
OpenStreetMap Nominatim (same provider as the hub's geocoder and the Trip
History page), cached in Redis so a coordinate is looked up at most once.
"""

import re

import frappe
import requests

NOMINATIM_URL = "https://nominatim.openstreetmap.org/reverse"
USER_AGENT = "NetraNext-HR-System/1.0"
REQUEST_TIMEOUT_SEC = 6
CACHE_PREFIX = "netranext:reverse_geocode:"
CACHE_TTL_SEC = 30 * 24 * 3600
# "No address exists for this point" is remembered for a while; a transient
# provider failure (timeout, 429, 5xx) only briefly, so the desk pages can
# retry shortly after without hammering a provider that is down.
MISS_TTL_SEC = 15 * 60
ERROR_TTL_SEC = 20
_MISS = "__none__"
_ERROR = "__error__"

_COORD_RE = re.compile(r"^\s*([-+]?\d{1,3}(?:\.\d+)?)\s*,\s*([-+]?\d{1,3}(?:\.\d+)?)\s*$")

# Most specific place first: a named landmark, then road, area, city.
_POI_KEYS = (
	"amenity",
	"building",
	"shop",
	"tourism",
	"office",
	"leisure",
	"historic",
	"aeroway",
	"railway",
)
_ROAD_KEYS = ("road", "pedestrian", "footway", "highway")
_AREA_KEYS = ("neighbourhood", "suburb", "quarter", "residential", "city_district", "hamlet")
_CITY_KEYS = ("city", "town", "village", "municipality", "county", "state_district", "state")


def _valid(lat, lng):
	return -90 <= lat <= 90 and -180 <= lng <= 180 and not (lat == 0 and lng == 0)


def to_coordinates(lat, lng):
	"""Floats for a valid lat/lng pair, else None."""
	try:
		lat, lng = float(lat), float(lng)
	except (TypeError, ValueError):
		return None
	return (lat, lng) if _valid(lat, lng) else None


def parse_coordinates(text):
	"""(lat, lng) when `text` is a raw "lat, lng" string, else None."""
	match = _COORD_RE.match(str(text or ""))
	return to_coordinates(match.group(1), match.group(2)) if match else None


def format_address(data):
	"""Short, most relevant address from a Nominatim reverse response."""
	if not isinstance(data, dict):
		return None
	address = data.get("address") or {}
	parts = []

	def add(value):
		value = (value or "").strip()
		if value and value not in parts:
			parts.append(value)

	name = data.get("name")
	if name and any(address.get(k) == name for k in _POI_KEYS):
		add(name)
	for keys in (_ROAD_KEYS, _AREA_KEYS, _CITY_KEYS):
		add(next((address.get(k) for k in keys if address.get(k)), None))

	if parts:
		return ", ".join(parts)
	display = (data.get("display_name") or "").split(",")
	return ", ".join(p.strip() for p in display[:3] if p.strip()) or None


def reverse_geocode(lat, lng):
	"""Readable address for the coordinates, or None when unavailable."""
	coords = to_coordinates(lat, lng)
	if not coords:
		return None
	lat, lng = coords
	cache_key = f"{CACHE_PREFIX}{lat:.5f},{lng:.5f}"
	cache = frappe.cache()

	cached = cache.get_value(cache_key)
	if cached:
		return None if cached in (_MISS, _ERROR) else cached

	address = None
	transient = False
	try:
		response = requests.get(
			NOMINATIM_URL,
			params={"format": "jsonv2", "lat": f"{lat:.6f}", "lon": f"{lng:.6f}", "zoom": 18, "addressdetails": 1},
			headers={"User-Agent": USER_AGENT, "Accept-Language": "en"},
			timeout=REQUEST_TIMEOUT_SEC,
		)
		if response.status_code == 200:
			address = format_address(response.json())
		else:
			transient = True
	except Exception:
		transient = True
		frappe.log_error(title="NetraNext reverse geocoding failed", message=frappe.get_traceback())

	if address:
		cache.set_value(cache_key, address, expires_in_sec=CACHE_TTL_SEC)
	elif transient:
		cache.set_value(cache_key, _ERROR, expires_in_sec=ERROR_TTL_SEC)
	else:
		cache.set_value(cache_key, _MISS, expires_in_sec=MISS_TTL_SEC)
	return address


@frappe.whitelist()
def get_address(latitude=None, longitude=None):
	"""Desk endpoint: readable address for a coordinate pair (None if unknown)."""
	return reverse_geocode(latitude, longitude)
