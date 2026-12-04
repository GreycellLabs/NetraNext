"""Repair the NetraNext v16 Workspace Sidebar created by desktop_setup.

The workspace JSON itself is re-synced by `bench migrate` (its `modified` was
bumped), but desktop_setup only creates the Workspace Sidebar once, so sites
that already have it keep the old navigation:

* "Trip Details" pointed at the Trip History page.
* "Face Checkin Approvals" was missing from the Approvals section.

Only those two items are touched; any other sidebar customization is kept.
Frappe v15 has no Workspace Sidebar, so the patch is a no-op there.
"""
import frappe

SIDEBAR = "NetraNext"
TRIP_DETAILS_PAGE = "netranext-trip-details"
OLD_TRIP_DETAILS_TARGET = "netranext-trip-history"
FACE_APPROVAL = "NetraNext Face Checkin Approval"
LOCATION_APPROVAL = "NetraNext Location Checkin Approval"


def fix_items(items, add_face_approval=True):
	"""Mutate sidebar item rows in place; return the new item dict to insert
	(and its index) or None. Rows are dict-like Frappe child docs."""
	for item in items:
		if item.get("label") == "Trip Details" and item.get("link_to") == OLD_TRIP_DETAILS_TARGET:
			item.link_to = TRIP_DETAILS_PAGE
	if not add_face_approval or any(item.get("link_to") == FACE_APPROVAL for item in items):
		return None
	anchor = next((i for i, item in enumerate(items) if item.get("link_to") == LOCATION_APPROVAL), None)
	if anchor is None:
		return None
	child = items[anchor].get("child") or 0
	row = {"label": "Face Checkin Approvals", "type": "Link", "link_type": "DocType",
	       "link_to": FACE_APPROVAL, "icon": "scan-face", "child": child}
	return anchor + 1, row


def execute():
	if not frappe.db.exists("DocType", "Workspace Sidebar") or not frappe.db.exists("Workspace Sidebar", SIDEBAR):
		return
	if not frappe.db.exists("Page", TRIP_DETAILS_PAGE):
		return
	sidebar = frappe.get_doc("Workspace Sidebar", SIDEBAR)
	items = list(sidebar.get("items") or [])
	before = [(item.get("label"), item.get("link_to")) for item in items]
	insert = fix_items(items, add_face_approval=bool(frappe.db.exists("DocType", FACE_APPROVAL)))
	if insert:
		index, row = insert
		new_row = sidebar.append("items", row)
		items.insert(index, new_row)
		sidebar.set("items", items)
		for idx, item in enumerate(items, start=1):
			item.idx = idx
	if insert or before != [(item.get("label"), item.get("link_to")) for item in items]:
		previous = frappe.flags.get("in_import")
		frappe.flags.in_import = True
		try:
			sidebar.save(ignore_permissions=True)
		finally:
			frappe.flags.in_import = previous
