from frappe.apps import is_desk_apps as _is_desk_apps

app_name = "netranext_client"
app_title = "NetraNext Client"
app_publisher = "meet"
app_description = "Client management app"
app_email = "meet.vaghasiya@egreycell.com"
app_license = "mit"

# Apps
# ------------------

# required_apps = []

add_to_apps_screen = [
	{
		"name": "netranext_client",
		"logo": "/assets/netranext_client/images/netranext-logo.svg",
		"title": "NetraNext",
		# Frappe also uses this route as an implicit/default post-login path.
		# Enter Desk normally; the Workspace/desktop icon remains the manual
		# NetraNext destination. Do not force a workspace from the app launcher.
		# Use the framework's own classifier: newer v16 uses /desk, while
		# v15 and earlier v16 builds use /app. No version-number guessing.
		"route": "/desk" if _is_desk_apps([{"route": "/desk"}]) else "/app",
		"has_permission": "netranext_client.netranext.boot.has_app_permission",
	}
]


# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/netranext_client/css/netranext_client.css"
# app_include_js = "/assets/netranext_client/js/netranext_client.js"

# include js, css files in header of web template
web_include_js = "/assets/netranext_client/config/api_config.js"
# web_include_css = "/assets/netranext_client/css/netranext_client.css"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "netranext_client/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# Page specific CSS
page_css = {
    "netranext-dashboard": "/assets/netranext_client/css/netranext_dashboard.css",
    "netranext-live-tracking": "/assets/netranext_client/css/netranext_live_tracking.css",
    "netranext-trip-history": "/assets/netranext_client/css/netranext_trip_history.css",
    "netranext-trip-details": "/assets/netranext_client/css/netranext_trip_details.css"
}

# include js in doctype views
doctype_js = {"Employee Checkin" : "public/js/employee_checkin.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "netranext_client/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Custom Pages & Boot Extensions
# ------------------------------

extend_bootinfo = [
    "netranext_client.netranext.boot.boot_session"
]

# Purge per-user permission caches on every login so stale module lists
# (built before a migrate/role change) never hide the NetraNext workspace.
on_session_creation = [
    "netranext_client.netranext.boot.on_session_creation"
]

# Page routes and icons
pages_dict = {
    "netranext-dashboard": {
        "title": "NetraNext Dashboard",
        "route": "/app/netranext-dashboard",
        "icon": "fa-dashboard",
        "roles": ["System Manager", "HR Manager", "HR User", "Employee", "All"]
    },
    "netranext-live-tracking": {
        "title": "Live Tracking",
        "route": "/app/netranext-live-tracking",
        "icon": "fa-map-marker",
        "roles": ["System Manager", "HR Manager", "HR User", "Employee", "All"]
    },
    "netranext-trip-history": {
        "title": "Trip History",
        "route": "/app/netranext-trip-history",
        "icon": "fa-history",
        "roles": ["System Manager", "HR Manager", "HR User", "Employee", "All"]
    },
    "netranext-trip-details": {
        "title": "Trip Details",
        "route": "/app/netranext-trip-details",
        "icon": "fa-info-circle",
        "roles": ["System Manager", "HR Manager", "HR User", "Employee", "All"]
    },
    "netranext-expense-claims": {
        "title": "Expense Claim List",
        "route": "/app/netranext-expense-claims",
        "icon": "fa-money",
        "roles": ["System Manager", "HR Manager", "HR User", "Employee", "All"]
    }
}

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "netranext_client.utils.jinja_methods",
# 	"filters": "netranext_client.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "netranext_client.install.before_install"
# Create missing pages, Workspace/Sidebar and the v16 Desktop Icon.
# The same idempotent setup runs after migration for existing tenant sites.
after_install = "netranext_client.netranext.patches.register_pages.execute"

# Uninstallation
# ------------

# before_uninstall = "netranext_client.uninstall.before_uninstall"
# after_uninstall = "netranext_client.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "netranext_client.utils.before_app_install"
# after_app_install = "netranext_client.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "netranext_client.utils.before_app_uninstall"
# after_app_uninstall = "netranext_client.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "netranext_client.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Employee-owned NetraNext records: managers (incl. NetraNext Admin) see all,
# everyone else only records whose Employee.user_id is them.
permission_query_conditions = {
    "NetraNext Journey": "netranext_client.netranext.utils.trip_permissions.get_permission_query_conditions",
    "NetraNext Face Checkin Approval": "netranext_client.netranext.utils.trip_permissions.face_checkin_approval_conditions",
    "NetraNext Location Checkin Approval": "netranext_client.netranext.utils.trip_permissions.location_checkin_approval_conditions",
    "NetraNext Face Registration Request": "netranext_client.netranext.utils.trip_permissions.face_registration_request_conditions",
}
has_permission = {
    "NetraNext Journey": "netranext_client.netranext.utils.trip_permissions.has_permission",
    "NetraNext Face Checkin Approval": "netranext_client.netranext.utils.trip_permissions.has_permission",
    "NetraNext Location Checkin Approval": "netranext_client.netranext.utils.trip_permissions.has_permission",
    "NetraNext Face Registration Request": "netranext_client.netranext.utils.trip_permissions.has_permission",
}

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	# TC-40: disabling (or deleting) a user here revokes their mobile access on
	# the NetraNext Service; re-enabling clears the flag only (normal checks apply).
	"User": {
		"on_update": "netranext_client.netranext.apis.v1.mobile_user_access.on_user_update",
		"on_trash": "netranext_client.netranext.apis.v1.mobile_user_access.on_user_trash"
	},
	"Leave Application": {
		"on_submit": "netranext_client.netranext.apis.v1.sync.send_leave_notification_to_employee",
		"on_cancel": "netranext_client.netranext.apis.v1.sync.send_leave_notification_to_employee"
	},
	# Task-assignment push notifications: transition capture only (see
	# docs/TODO_ASSIGNMENT_PUSH_NOTIFICATION_RESEARCH.md §5.1). Handlers
	# never raise — the assignment itself must succeed independently.
	"ToDo": {
		"after_insert": "netranext_client.netranext.events.todo_assignment.on_todo_after_insert",
		"on_update": "netranext_client.netranext.events.todo_assignment.on_todo_update",
		"on_trash": "netranext_client.netranext.events.todo_assignment.on_todo_trash"
	},
	# Finance gate for attendance-based automatic trips (plan §13): a claim
	# covering an automatic trip can only be submitted after every required
	# odometer evidence is validated.
	"Expense Claim": {
		"on_submit": "netranext_client.netranext.doctype.netranext_journey.netranext_journey.validate_expense_claim_evidence"
	}
}

# Scheduled Tasks
# ---------------

scheduler_events = {
	"cron": {
		# Durable recovery for the assignment-event outbox. The fast path is
		# the after-commit enqueue in events/todo_assignment.py; this sweep
		# closes the crash-between-commit-and-enqueue gap.
		"*/2 * * * *": [
			"netranext_client.netranext.utils.assignment_outbox.relay_pending_assignment_events"
		],
		# Attendance trips: keep the shift-end countdown current and end trips
		# whose (possibly snoozed) deadline passed. Ends the journey only; it
		# never records an attendance check-out.
		"* * * * *": [
			"netranext_client.netranext.utils.attendance_trip_end.process_due_auto_ends"
		]
	}
}

# Testing
# -------

# before_tests = "netranext_client.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "netranext_client.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "netranext_client.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["netranext_client.utils.before_request"]
# after_request = ["netranext_client.utils.after_request"]

# Job Events
# ----------
# before_job = ["netranext_client.utils.before_job"]
# after_job = ["netranext_client.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"netranext_client.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# NetraNext API Endpoints
# -------------------------------
# Whitelisted API methods for tenant bench sync
api_whitelisted_methods = [
    "netranext_client.netranext.apis.v1.sync.get_employee_data",
    "netranext_client.netranext.apis.v1.sync.get_employee_faces",
    "netranext_client.netranext.apis.v1.sync.get_all_employees",
    "netranext_client.netranext.apis.v1.sync.store_attendance",
    "netranext_client.netranext.apis.v1.sync.store_face",
    "netranext_client.netranext.apis.v1.sync.store_journey",
    "netranext_client.netranext.apis.v1.sync.update_employee_device_id",
    "netranext_client.netranext.apis.v1.sync.health_check",
    "netranext_client.netranext.apis.v1.dashboard.get_dashboard_data",
    "netranext_client.netranext.apis.v1.sync.get_shift_reminders",
    "netranext_client.netranext.apis.v1.sync.get_upcoming_shift_reminders",
    "netranext_client.netranext.apis.v1.sync.validate_shift_reminder",
    "netranext_client.netranext.apis.v1.sync.validate_trip_reminder",
    # Attendance-based automatic trip tracking (plan §11)
    "netranext_client.netranext.apis.v1.quick_login.create_quick_login_token",
    "netranext_client.netranext.apis.v1.quick_login.redeem_quick_login_token",
    "netranext_client.netranext.apis.v1.todo.validate_assignment_event",
    "netranext_client.netranext.apis.v1.todo.get_assigned_todos",
    "netranext_client.netranext.apis.v1.todo.get_assignment_details",
]

# Custom Fields
# -------------------------------
custom_fields = {
    "Employee": [
        {
            "fieldname": "custom_assigned_locations_section",
            "fieldtype": "Section Break",
            "label": "Assigned Locations",
            "insert_after": "status"
        },
        {
            "fieldname": "custom_assigned_locations",
            "fieldtype": "Table",
            "label": "Assigned Locations",
            "options": "NetraNext Employee Location",
            "insert_after": "custom_assigned_locations_section"
        }
    ],
    "Employee Checkin": [
        {
            "fieldname": "log_type_col",
            "fieldtype": "Column Break",
            "insert_after": "log_type"
        },
        {
            "fieldname": "attendance_proof_section",
            "fieldtype": "Section Break",
            "label": "Attendance Proof",
            "insert_after": "skip_auto_attendance"
        },
        {
            "fieldname": "photo_proof",
            "fieldtype": "Attach Image",
            "label": "Photo Proof",
            "insert_after": "attendance_proof_section",
            "hidden": 0,
            "reqd": 0,
            "read_only": 1,
            "description": "Actual photo captured during attendance"
        },
        {
            "fieldname": "photo_preview",
            "fieldtype": "Image",
            "label": "Photo Preview",
            "insert_after": "photo_proof",
            "options": "photo_proof",
            "hidden": 0,
            "read_only": 1
        },
        {
            "fieldname": "attendance_proof_col",
            "fieldtype": "Column Break",
            "insert_after": "photo_preview"
        },
        {
            "fieldname": "location_address",
            "fieldtype": "Text",
            "label": "Location Address",
            "insert_after": "attendance_proof_col",
            "hidden": 0,
            "reqd": 0,
            "read_only": 1
        },
        {
            "fieldname": "location_map",
            "fieldtype": "HTML",
            "label": "Location Map",
            "insert_after": "location_address"
        },
        {
            "fieldname": "custom_location_status",
            "fieldtype": "Select",
            "label": "Location Status",
            "options": "Approved\nPending Approval\nRejected",
            "default": "Approved",
            "insert_after": "location_map",
            "read_only": 1
        },
        {
            "fieldname": "custom_face_status",
            "fieldtype": "Select",
            "label": "Face Status",
            "options": "Approved\nPending Approval\nRejected",
            "default": "Approved",
            "insert_after": "custom_location_status",
            "read_only": 1
        },
        {
            "fieldname": "custom_face_failure_reason",
            "fieldtype": "Select",
            "label": "Face Failure Reason",
            "options": "Match Failure\nNo Face Detected\nMultiple Faces\nService Error",
            "insert_after": "custom_face_status",
            "read_only": 1
        }
    ]
}


after_migrate = [
    # NOTE: a top-level `custom_fields` dict is NOT processed by this Frappe
    # version — custom fields must be created via create_custom_fields().
    "netranext_client.netranext.patches.create_expense_claim_fields.execute",
    # Preserve administrator navigation/role settings; create only missing records.
    "netranext_client.netranext.patches.register_pages.execute",
    "netranext_client.netranext.patches.simplify_attendance_journeys.execute"
]


# CORS Configuration for Central Server Access
# --------------------------------------------
allow_cors_requests = [
    "netranext.apis.v1.*"
]

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

