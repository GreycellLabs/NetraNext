"""Settings > Mobile User Access: assign this tenant's users within the Service Count.

The Service is the central authority: it stores the per-user grants, owns the
tenant's Count and enforces it on every write. This module only lets an
authorized tenant administrator pick users *from this site* and forwards the
change to the Service with the tenant Integration Token. No grant data is
stored on the Client, so the two sides can never drift apart.
"""
import frappe
import requests
from frappe import _

from netranext_client.constants import DEFAULT_CENTRAL_SERVER_URL

MANAGER_ROLES = ("System Manager", "NetraNext Admin")
SERVICE_METHOD = "/api/method/netranext.apis.v1.mobile_access.{}"
TIMEOUT = 15
RESERVED_USERS = ("Administrator", "Guest")


class ServiceError(Exception):
	def __init__(self, message, code=None):
		super().__init__(message)
		self.message, self.code = message, code


def _require_manager():
	frappe.only_for(MANAGER_ROLES)


def _settings():
	settings = frappe.get_single("NetraNext Settings")
	token = settings.get_password("api_key", raise_exception=False) or ""
	if not token:
		frappe.throw(_("Configure the Integration Token in NetraNext Settings first."))
	tenant_id = (settings.tenant_id or "").strip()
	if not tenant_id:
		frappe.throw(_("Complete the NetraNext Settings connection (Test Connection) to establish the "
					   "Tenant ID."))
	return (settings.central_server_url or DEFAULT_CENTRAL_SERVER_URL).rstrip("/"), token, tenant_id


def _call_service(method, payload=None):
	base_url, token, tenant_id = _settings()
	headers = {"X-NetraNext-Token": token, "X-Tenant-ID": tenant_id, "Accept": "application/json"}
	try:
		response = requests.post(base_url + SERVICE_METHOD.format(method), json=payload or {},
								 headers=headers, timeout=TIMEOUT, allow_redirects=False)
	except requests.RequestException:
		frappe.log_error(title="NetraNext Mobile User Access", message=frappe.get_traceback())
		raise ServiceError(_("Could not reach the NetraNext Service. Please try again later."),
						   "SERVICE_UNAVAILABLE")
	try:
		body = response.json()
	except ValueError:
		raise ServiceError(_("The NetraNext Service returned an unexpected response (HTTP {0}).").format(
			response.status_code), "SERVICE_INVALID_RESPONSE")
	result = body.get("message") if isinstance(body, dict) else None
	if not isinstance(result, dict):
		raise ServiceError(_("The NetraNext Service returned an unexpected response (HTTP {0}).").format(
			response.status_code), "SERVICE_INVALID_RESPONSE")
	if result.get("status") != "success":
		raise ServiceError(str(result.get("message") or _("The NetraNext Service rejected the request.")),
						   result.get("code"))
	data = result.get("data")
	if not isinstance(data, dict) or data.get("tenant_id") != tenant_id:
		raise ServiceError(_("The NetraNext Service returned data for a different tenant."),
						   "TENANT_IDENTITY_MISMATCH")
	return data


def _decorate(data):
	"""Add local display names; the Service only knows canonical User IDs."""
	users = data.get("users") or []
	ids = [row.get("tenant_user") for row in users if row.get("tenant_user")]
	names = {}
	if ids:
		fields = ["name", "full_name", "enabled"]
		for row in frappe.get_all("User", filters={"name": ["in", ids]}, fields=fields):
			names[row.name.lower()] = row
	for row in users:
		local = names.get((row.get("tenant_user") or "").lower())
		row["full_name"] = local.full_name if local else None
		row["user_exists"] = bool(local)
		row["user_enabled"] = bool(local and local.enabled)
	return data


def _validate_local_user(user):
	user = (user or "").strip()
	if not user or user in RESERVED_USERS:
		frappe.throw(_("Select a user from this site."))
	record = frappe.db.get_value("User", user, ["name", "enabled"], as_dict=True)
	if not record:
		frappe.throw(_("User {0} does not exist on this site.").format(user))
	if not record.enabled:
		frappe.throw(_("User {0} is disabled.").format(user))
	return record.name


def _run(method, payload=None):
	try:
		return _decorate(_call_service(method, payload))
	except ServiceError as error:
		frappe.throw(error.message, title=_("Mobile User Access"))


@frappe.whitelist()
def get_status():
	"""Count, used/remaining and assigned users for this tenant."""
	_require_manager()
	return _run("client_get_status")


@frappe.whitelist(methods=["POST"])
def save_user(user=None, valid_from=None, valid_until=None, expected_modified=None):
	"""Add a user (subject to the Service Count) or change their validity dates."""
	_require_manager()
	user = _validate_local_user(user)
	if not valid_from or not valid_until:
		frappe.throw(_("Valid From and Valid Until are required."))
	return _run("client_set_user", {"tenant_user": user, "valid_from": valid_from, "valid_until": valid_until,
									"expected_modified": expected_modified or None,
									"assigned_by": frappe.session.user})


@frappe.whitelist(methods=["POST"])
def remove_user(user=None):
	"""Remove a user's mobile access (frees a slot). Works for users since deleted locally."""
	_require_manager()
	user = (user or "").strip()
	if not user:
		frappe.throw(_("Select a user."))
	return _run("client_remove_user", {"tenant_user": user})
