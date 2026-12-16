"""Settings > Mobile User Access: select this tenant's users within the Service Count.

The Service is the central authority: it owns the tenant's Count and the
subscription Start Date / End Date, stores the selected users and enforces the
Count on every write. Every selected user inherits the tenant's dates; there are
no per-user dates. This module only lets an authorized tenant administrator
pick or remove users *from this site* and forwards the change to the Service
with the tenant Integration Token. Nothing is stored on the Client, so the
displayed dates always reflect the Service (e.g. after a renewal).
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
	"""Count, used/remaining, subscription Start/End Date and selected users for this tenant."""
	_require_manager()
	return _run("client_get_status")


def _assert_can_add(user):
	"""TC-28: refuse new assignments the Service would refuse (expired / not configured).

	The Service enforces the same rules; this check gives the administrator a
	clear message even if the page was opened before the subscription ended.
	"""
	status = _run("client_get_status")
	if any((row.get("tenant_user") or "").lower() == user.lower() for row in status.get("users") or []):
		return  # already selected: saving is a no-op
	subscription = status.get("subscription_status")
	if subscription == "Expired":
		frappe.throw(_("Your company's mobile subscription expired on {0}. Users cannot be added until your "
					   "NetraNext administrator renews it.").format(status.get("end_date")),
					 title=_("Subscription expired"))
	if not status.get("configured") or subscription == "Not Configured":
		frappe.throw(_("Mobile access is not configured for your company. Contact your NetraNext administrator."))
	if status.get("tenant_status") != "Active":
		frappe.throw(_("Your company's NetraNext service is inactive."))


@frappe.whitelist(methods=["POST"])
def save_user(user=None):
	"""Select a user (subject to the Service Count). Dates come from the Service only."""
	_require_manager()
	user = _validate_local_user(user)
	_assert_can_add(user)
	return _run("client_set_user", {"tenant_user": user, "assigned_by": frappe.session.user})


@frappe.whitelist(methods=["POST"])
def remove_user(user=None):
	"""Remove a user's mobile access (frees a slot). Works for users since deleted locally."""
	_require_manager()
	user = (user or "").strip()
	if not user:
		frappe.throw(_("Select a user."))
	return _run("client_remove_user", {"tenant_user": user})


# ---------------------------------------------------------------------------
# TC-40: tell the Service when a user is disabled / re-enabled on this site
# ---------------------------------------------------------------------------

def _push_user_state(user, enabled):
	try:
		_call_service("client_set_user_state", {"tenant_user": user, "enabled": 1 if enabled else 0})
	except Exception:
		# Never block the User change. The Service also re-checks this site's
		# enabled users on every token refresh.
		frappe.log_error(title="NetraNext Mobile User Access: user state sync failed",
						 message=frappe.get_traceback())


def _settings_ready():
	try:
		settings = frappe.get_single("NetraNext Settings")
		return bool(settings.tenant_id and settings.get_password("api_key", raise_exception=False))
	except Exception:
		return False


def on_user_update(doc, method=None):
	"""User ``on_update``: push enable/disable changes after the transaction commits."""
	if doc.name in RESERVED_USERS or doc.is_new() or not doc.has_value_changed("enabled"):
		return
	if not _settings_ready():
		return
	user, enabled = doc.name, bool(doc.enabled)
	frappe.db.after_commit.add(lambda: _push_user_state(user, enabled))


def on_user_trash(doc, method=None):
	"""A deleted user loses mobile access like a disabled one."""
	if doc.name in RESERVED_USERS or not _settings_ready():
		return
	user = doc.name
	frappe.db.after_commit.add(lambda: _push_user_state(user, False))
