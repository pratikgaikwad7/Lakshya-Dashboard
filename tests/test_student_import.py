from unittest import TestCase
from unittest.mock import Mock, patch

import pandas as pd

from services.excel.student_import import import_students, prepare_student_rows


class StudentImportTests(TestCase):
    @patch("services.excel.student_import.update_student")
    @patch("services.excel.student_import.add_student", return_value=22)
    @patch("services.excel.student_import.get_db_connection")
    @patch("services.excel.student_import.pd.read_excel")
    def test_same_ticket_number_updates_existing_student(
        self, read_excel, get_db_connection, add_student, update_student
    ):
        read_excel.return_value = pd.DataFrame([
            {"Full Name": "Existing Student", "Ticket No": "T-100", "Gender": "Male"},
            {"Full Name": "New Student", "Ticket No": "T-200", "Gender": "Female"},
        ])
        cursor = Mock()
        cursor.fetchall.return_value = [(11, "T-100", "Pune", "dropped")]
        connection = Mock()
        connection.cursor.return_value = cursor
        get_db_connection.return_value = connection

        result = import_students(Mock())

        self.assertEqual(result["inserted"], 1)
        self.assertEqual(result["updated"], 1)
        self.assertEqual(result["skipped"], 0)
        update_student.assert_called_once()
        self.assertEqual(update_student.call_args.args[0], 11)
        self.assertEqual(update_student.call_args.args[1]["ticket_no"], "T-100")
        add_student.assert_called_once()
        self.assertEqual(add_student.call_args.args[0]["ticket_no"], "T-200")


class StudentRecordMappingTests(TestCase):
    def test_legacy_aliases_year_date_and_ignored_columns(self):
        frame = pd.DataFrame([{
            '2. Full Name of Student': 'A Student', '3. P. NO': 542654.0,
            '4. Gender': 'Male\xa0', 'Mobile Number': 9975169791.0,
            'Email ID': 'a@example.com', 'Current department': 'Testing',
            'BC Number': 5120009.0, 'Reporting Manager Name': 'Manager',
            'Batch Year2': 24, 'Date Of Joining': '23/09/24',
            'Batch NO': 'Lakshy Batch 99', 'Status': 'dropped', 'BITA CGPA': 9.9,
        }])
        rows, errors, skipped = prepare_student_rows(frame)
        self.assertEqual((errors, skipped), ([], 0))
        payload = rows[0][1]
        self.assertEqual(payload['batch_year'], 2024)
        self.assertEqual(payload['batch_no'], 1)
        self.assertEqual(payload['date_of_joining'], '2024-09-23')
        self.assertEqual(payload['ticket_no'], '542654')
        self.assertEqual(payload['mobile_no'], '9975169791')
        self.assertEqual(payload['bc_no'], '5120009')
        self.assertEqual(payload['department'], 'Testing')
        self.assertEqual(payload['status'], 'active')
        self.assertNotIn('bits_cgpa', payload)

    def test_day_first_dates_and_optional_blanks(self):
        frame = pd.DataFrame([{'Full Name': 'Student', 'Ticket No': 'T-2', 'Gender': 'Female',
                               'Batch Year': '25', 'Date of Joining': '04.09.2026',
                               'Department 1': 'Quality', 'Reporting Manager 1': 'Manager'}])
        rows, errors, _ = prepare_student_rows(frame)
        self.assertEqual(errors, [])
        payload = rows[0][1]
        self.assertEqual(payload['date_of_joining'], '2026-09-04')
        self.assertEqual((payload['batch_year'], payload['batch_no']), (2025, 2))
        self.assertEqual(payload['mobile_no'], '')
        self.assertIsNone(payload['bits_stream'])

    def test_bad_values_duplicate_ticket_and_unmapped_footer(self):
        frame = pd.DataFrame([
            {'Full Name': 'One', 'Ticket No': 'T-1', 'Gender': 'Male', 'Batch Year': 26},
            {'Full Name': 'Duplicate', 'Ticket No': 't-1', 'Gender': 'Male', 'Batch Year': 26},
            {'Full Name': 'Invalid', 'Ticket No': 'T-3', 'Gender': 'Male', 'Date of Joining': '31.02.2026'},
            {'Unmapped note': 'Resigned'},
        ])
        rows, errors, skipped = prepare_student_rows(frame)
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(errors), 2)
        self.assertEqual(skipped, 1)
        self.assertEqual(rows[0][1]['batch_no'], 3)
