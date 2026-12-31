"""Scheduled Trip time and in-progress lock validation, without a DB."""
import importlib.util
from datetime import datetime
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

IN_PROGRESS = "This trip is currently in progress and cannot be modified."
BAD_TIME = "End time must be greater than start time."


class ValidationError(Exception):
    pass


class ScheduledTripValidationTests(unittest.TestCase):
    def setUp(self):
        self.frappe = MagicMock()
        self.frappe._.side_effect = lambda m: m
        self.frappe.utils.get_datetime.side_effect = lambda v: v
        self.frappe.throw.side_effect = lambda m: (_ for _ in ()).throw(ValidationError(m))
        modules = patch.dict(sys.modules, {
            'frappe': self.frappe,
            'frappe.model': types.ModuleType('frappe.model'),
            'frappe.model.document': types.SimpleNamespace(Document=object),
        })
        modules.start()
        self.addCleanup(modules.stop)
        path = Path(__file__).resolve().parents[1] / 'netranext_client/netranext/doctype/scheduled_trip/scheduled_trip.py'
        spec = importlib.util.spec_from_file_location('scheduled_trip_validation', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.module = module

    def make(self, before=None, **changes):
        """before=None -> new doc. Otherwise the stored values; changes are the edits."""
        stored = dict(status='Scheduled', employee='EMP-1', destination_address='ADDR-1',
                      scheduled_start_time=datetime(2026, 12, 1, 9),
                      scheduled_end_time=datetime(2026, 12, 1, 17))
        stored.update(before or {})
        trip = self.module.ScheduledTrip()
        for key, value in {**stored, **changes}.items():
            setattr(trip, key, value)
        trip.is_new = lambda: before is None
        trip.get_doc_before_save = lambda: types.SimpleNamespace(**stored)
        trip.has_value_changed = lambda f: getattr(trip, f) != stored[f]
        return trip

    # --- time validation
    def test_end_before_start_rejected(self):
        trip = self.make(scheduled_end_time=datetime(2026, 12, 1, 8))
        with self.assertRaisesRegex(ValidationError, BAD_TIME):
            trip.validate()

    def test_end_equal_start_rejected(self):
        trip = self.make(scheduled_end_time=datetime(2026, 12, 1, 9))
        with self.assertRaisesRegex(ValidationError, BAD_TIME):
            trip.validate()

    def test_end_after_start_saves(self):
        self.make().validate()

    def test_edit_to_invalid_time_rejected(self):
        trip = self.make(before={}, scheduled_end_time=datetime(2026, 12, 1, 9))
        with self.assertRaisesRegex(ValidationError, BAD_TIME):
            trip.validate()

    def test_status_only_save_of_legacy_bad_times_not_blocked(self):
        legacy = dict(status='In Progress', scheduled_end_time=datetime(2026, 12, 1, 8))
        self.make(before=legacy, status='Completed').validate()

    # --- in-progress lock
    def test_upcoming_trip_editable(self):
        self.make(before={}, destination_address='ADDR-2').validate()

    def test_in_progress_detail_edit_blocked(self):
        for field, value in (('destination_address', 'ADDR-2'),
                             ('scheduled_start_time', datetime(2026, 12, 1, 8)),
                             ('scheduled_end_time', datetime(2026, 12, 1, 18)),
                             ('employee', 'EMP-2')):
            trip = self.make(before={'status': 'In Progress'}, **{field: value})
            with self.assertRaisesRegex(ValidationError, IN_PROGRESS):
                trip.validate()

    def test_in_progress_revert_to_scheduled_blocked(self):
        trip = self.make(before={'status': 'In Progress'}, status='Scheduled')
        with self.assertRaisesRegex(ValidationError, IN_PROGRESS):
            trip.validate()

    def test_sync_updates_and_completion_allowed(self):
        self.make(before={'status': 'Scheduled'}, status='In Progress', journey_reference='J-1').validate()
        self.make(before={'status': 'In Progress'}, status='Completed', journey_reference='J-1').validate()
        self.make(before={'status': 'In Progress'}, status='In Progress').validate()  # idempotent sync

    def test_completed_trip_keeps_existing_rules(self):
        self.make(before={'status': 'Completed'}, destination_address='ADDR-2').validate()


if __name__ == '__main__':
    unittest.main()
