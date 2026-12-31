import frappe
from frappe.model.document import Document


IN_PROGRESS_MESSAGE = "This trip is currently in progress and cannot be modified."
INVALID_TIME_MESSAGE = "End time must be greater than start time."

# Details a user edits; status and journey_reference are deliberately absent:
# the mobile sync (sync.py) updates those when a trip starts or completes.
LOCKED_WHILE_IN_PROGRESS = (
    "employee",
    "destination_address",
    "scheduled_start_time",
    "scheduled_end_time",
)


class ScheduledTrip(Document):
    def validate(self):
        self.validate_schedule_times()
        self.validate_not_in_progress()

    def validate_schedule_times(self):
        """End must be after start. Checked on creation and whenever either
        time changes, so a status-only save (e.g. completion by sync) of a
        legacy row is never blocked."""
        if not (self.scheduled_start_time and self.scheduled_end_time):
            return
        before = None if self.is_new() else self.get_doc_before_save()
        if before and not (
            self.has_value_changed("scheduled_start_time") or self.has_value_changed("scheduled_end_time")
        ):
            return
        get_datetime = frappe.utils.get_datetime
        if get_datetime(self.scheduled_end_time) <= get_datetime(self.scheduled_start_time):
            frappe.throw(frappe._(INVALID_TIME_MESSAGE))

    def validate_not_in_progress(self):
        """Server-side lock for trips the mobile app has started. Applies to
        every save path (desk, REST, API) but still lets status move on to
        Completed/Cancelled and journey_reference be linked."""
        if self.is_new():
            return
        before = self.get_doc_before_save()
        if not before or before.status != "In Progress":
            return
        changed = any(self.has_value_changed(field) for field in LOCKED_WHILE_IN_PROGRESS)
        # Moving back to Scheduled would re-open the assignment and show a
        # duplicate upcoming trip in the app.
        reverted = self.status == "Scheduled"
        if changed or reverted:
            frappe.throw(frappe._(IN_PROGRESS_MESSAGE))

    def after_insert(self):
        self.manage_todo()

    def on_update(self):
        self.manage_todo()

    def manage_todo(self):
        """Keep one current assignment; use ORM saves so ToDo hooks run."""
        user_id = frappe.db.get_value("Employee", self.employee, "user_id") if self.employee else None
        todos = frappe.get_all(
            "ToDo",
            filters={"reference_type": "Scheduled Trip", "reference_name": self.name},
            fields=["name", "allocated_to", "status"],
            order_by="creation asc",
        )
        current = None
        # Prefer the already-open row over historical closed duplicates.
        for row in sorted(todos, key=lambda row: row.status != "Open"):
            # Reassignment must retire the previous employee's task. Terminal
            # trips close ALL assignments, including legacy duplicate rows.
            keep = (
                self.status in ("Scheduled", "In Progress")
                and user_id
                and row.allocated_to == user_id
                and current is None
            )
            if keep:
                current = row
            elif row.status == "Open":
                todo = frappe.get_doc("ToDo", row.name)
                todo.status = "Closed"
                todo.save(ignore_permissions=True)

        # Starting a trip must not create/reopen an assignment. Scheduling
        # again does reopen it and emits a fresh assignment generation.
        if self.status != "Scheduled" or not user_id:
            return
        if current:
            if current.status != "Open":
                todo = frappe.get_doc("ToDo", current.name)
                todo.status = "Open"
                todo.save(ignore_permissions=True)
            return

        frappe.get_doc({
            "doctype": "ToDo",
            "allocated_to": user_id,
            "assigned_by": frappe.session.user,
            "reference_type": "Scheduled Trip",
            "reference_name": self.name,
            "description": f"Upcoming Trip scheduled to start at {self.scheduled_start_time}",
            "status": "Open",
            "date": frappe.utils.getdate(self.scheduled_start_time) if self.scheduled_start_time else frappe.utils.today(),
        }).insert(ignore_permissions=True)
