// Copyright (c) 2026, meet and contributors
// For license information, please see license.txt

const IN_PROGRESS_MESSAGE = __("This trip is currently in progress and cannot be modified.");
const INVALID_TIME_MESSAGE = __("End time must be greater than start time.");
const LOCKED_FIELDS = ["employee", "destination_address", "scheduled_start_time", "scheduled_end_time"];

frappe.ui.form.on("Scheduled Trip", {
	refresh(frm) {
		// Started from the mobile app: details are frozen (server enforces too).
		const locked = !frm.is_new() && frm.doc.status === "In Progress";
		LOCKED_FIELDS.forEach((f) => frm.set_df_property(f, "read_only", locked ? 1 : 0));
		frm.set_df_property("status", "read_only", locked ? 1 : 0);
		if (locked) {
			frm.disable_save();
			frm.set_intro(IN_PROGRESS_MESSAGE, "orange");
		}
	},

	validate(frm) {
		if (frm.doc.status === "In Progress" && !frm.is_new()) {
			frappe.throw(IN_PROGRESS_MESSAGE);
		}
		const { scheduled_start_time: start, scheduled_end_time: end } = frm.doc;
		if (start && end && frappe.datetime.str_to_obj(end) <= frappe.datetime.str_to_obj(start)) {
			frappe.throw(INVALID_TIME_MESSAGE);
		}
	},

	scheduled_end_time(frm) {
		const { scheduled_start_time: start, scheduled_end_time: end } = frm.doc;
		if (start && end && frappe.datetime.str_to_obj(end) <= frappe.datetime.str_to_obj(start)) {
			frappe.msgprint(INVALID_TIME_MESSAGE);
		}
	},
});
