"""Auto expense claims take the approver from the employee's HRMS record.

NetraNext Settings has no expense_approver field, so the claim must use the
Employee's own Expense Approver (the same source the desk form uses).
Run: python3 -m unittest discover -s tests -p test_expense_claim_approver.py
No bench or database required (frappe is stubbed).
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


class Record(dict):
	def __getattr__(self, name):
		return self.get(name)

	def __setattr__(self, name, value):
		self[name] = value

	def append(self, key, value):
		self.setdefault(key, []).append(value)


class ExpenseApproverTests(unittest.TestCase):
	def setUp(self):
		self.frappe = MagicMock()
		self.frappe.db.has_column.return_value = False
		self.frappe.utils.getdate.side_effect = lambda value: value
		self.frappe.get_single.return_value = Record(
			expense_rate=10, expense_claim_type='Travel', payable_account=None)
		self.claim = Record()
		self.claim.insert = MagicMock()
		self.frappe.new_doc.return_value = self.claim
		document = types.ModuleType('frappe.model.document')
		document.Document = Record
		utils = types.ModuleType('frappe.utils')
		utils.strip_html = lambda value: value
		self.modules = patch.dict(sys.modules, {
			'frappe': self.frappe, 'frappe.model.document': document, 'frappe.utils': utils})
		self.modules.start()
		module = load('journey_expense_under_test', ROOT / 'doctype' / 'netranext_journey' / 'netranext_journey.py')
		self.journey = module.NetraNextJourney(
			name='JRN-1', employee='EMP-1', distance_km=12, end_time='2026-12-01', journey_name='Visit')
		# Record.__setattr__ writes dict keys; bypass it so these instance
		# attributes shadow the real (database-backed) helper methods.
		for name, fn in (('_find_claim_for_trip', lambda: (None, None)),
		                 ('_find_employee_draft_trip_claim', lambda: None),
		                 ('_refresh_claim_trip_header', lambda claim, rate=None: None)):
			object.__setattr__(self.journey, name, fn)

	def tearDown(self):
		self.modules.stop()

	def run_with_employee(self, employee):
		self.frappe.get_doc.return_value = employee
		self.journey.create_expense_claim()
		self.claim.insert.assert_called_once()
		self.frappe.log_error.assert_not_called()

	def test_uses_employee_expense_approver(self):
		self.run_with_employee(Record(company='ACME', expense_approver='boss@x'))
		self.assertEqual(self.claim.expense_approver, 'boss@x')
		self.assertEqual(self.claim.expenses[0]['amount'], 120)

	def test_no_approver_leaves_field_unset(self):
		self.run_with_employee(Record(company='ACME'))
		self.assertNotIn('expense_approver', self.claim)


if __name__ == '__main__':
	unittest.main()
