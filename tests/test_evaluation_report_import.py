from datetime import date
from unittest import TestCase
from unittest.mock import Mock, patch

import pandas as pd

from services.excel.evaluation_import import import_evaluations
from models.evaluations.lifecycle import bulk_upsert_evaluations


class EvaluationReportImportTests(TestCase):
    def setUp(self):
        from schemas.evaluations import OJT_FIELDS
        annual = patch('models.evaluations.lifecycle.resolve_annual_marks', side_effect=lambda cursor, sid, sem, data, **kw: {field: data.get(field, 0) for field in ('training_marks', *OJT_FIELDS)})
        annual.start()
        self.addCleanup(annual.stop)
        # Lock the student once in the new annual phase as well as the report phase.
        self.lock = patch('models.evaluations.lifecycle.sync_annual_marks')
        self.lock.start()
        self.addCleanup(self.lock.stop)

    def run_import(self, row):
        with (patch('services.excel.evaluation_import.pd.read_excel', return_value=pd.DataFrame([row])),
              patch('services.excel.evaluation_import.get_student_ticket_id_map', return_value={'T-1': 1}),
              patch('services.excel.evaluation_import.bulk_upsert_evaluations', return_value=1) as save):
            result = import_evaluations(Mock())
            return result, save.call_args.args[0] if save.called else []

    def test_report_dates_lists_and_aliases(self):
        result, records = self.run_import({
            'Ticket No': 'T-1', 'Semester': 1, 'Plant Location': 'Pune PV',
            'BC Number': 'BC-1', 'Rotation Start Date': pd.Timestamp('2026-07-01'),
            'Rotation End Date': '2026-09-30', 'Skills': 'Safety; Quality\nSafety',
            'Achievements': 'Completed training',
        })
        self.assertEqual(result['success_count'], 1)
        placement = records[0]['placement']
        self.assertEqual(placement['start_date'], date(2026, 7, 1))
        self.assertEqual(placement['skills'], ['Safety', 'Quality'])
        self.assertEqual(placement['bc_no'], 'BC-1')

    def test_score_only_or_blank_report_does_not_touch_placements(self):
        for extra in ({}, {'Department': None, 'Skills': ' '}):
            _, records = self.run_import({'Ticket No': 'T-1', 'Semester': 1, **extra})
            self.assertNotIn('placement', records[0])

    def test_invalid_report_skips_scores_too(self):
        for extra in ({'Rotation Start Date': 'tomorrow'},
                      {'Rotation End Date': '2026-09-30'},
                      {'Rotation Start Date': '2026-09-30', 'Rotation End Date': '2026-07-01'},
                      {'Skills': ';'.join(str(i) for i in range(31))}):
            result, records = self.run_import({'Ticket No': 'T-1', 'Semester': 1, **extra})
            self.assertEqual(records, [])
            self.assertEqual(len(result['error_rows']), 1)

    def test_report_failure_rolls_back_scores(self):
        connection = Mock()
        cursor = connection.cursor.return_value
        cursor.fetchone.side_effect = [(1,), (1,), None]
        def execute(query, params):
            if 'INSERT INTO student_placements' in query:
                raise RuntimeError('write failed')
        cursor.execute.side_effect = execute
        with patch('models.evaluations.lifecycle.get_db_connection', return_value=connection):
            with self.assertRaises(RuntimeError):
                bulk_upsert_evaluations([{'student_id': 1, 'semester': 1, 'placement': {'department': 'Production'}}])
        connection.rollback.assert_called_once()
        connection.commit.assert_not_called()

    def test_only_provided_columns_are_updated_and_revision_increases(self):
        connection = Mock()
        cursor = connection.cursor.return_value
        cursor.fetchone.side_effect = [(1,), (1,), (date(2026, 7, 1), None)]
        with patch('models.evaluations.lifecycle.get_db_connection', return_value=connection):
            bulk_upsert_evaluations([{'student_id': 1, 'semester': 1, 'placement': {'department': 'Production'}}])
        sql, params = cursor.execute.call_args.args
        update = sql.split('DO UPDATE SET')[1]
        self.assertIn('"department" = EXCLUDED."department"', update)
        self.assertIn('revision = student_placements.revision + 1', update)
        self.assertNotIn('"skills"', update)
        self.assertEqual(params, (1, 1, 'Production', '[]', '[]'))
        connection.commit.assert_called_once()

    def test_downloaded_template_includes_report_headers(self):
        from io import BytesIO
        from openpyxl import load_workbook
        from app import create_app
        from config import TestingConfig
        from models.user_model import User
        app = create_app(TestingConfig)
        client = app.test_client()
        with client.session_transaction() as session:
            session['_user_id'] = '1'
            session['_fresh'] = True
        admin = User({'id': 1, 'username': 'admin', 'role': 'Admin', 'plant_location': None})
        with patch('models.user_model.get_user_by_id', return_value=admin):
            response = client.get('/evaluations/upload-excel/template')
        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(BytesIO(response.data))
        for name in ('Evaluations', 'Example'):
            headers = [cell.value for cell in workbook[name][1]]
            self.assertIn('Course Year', headers)
            self.assertNotIn('Semester Status', headers)
            self.assertIn('Rotation Start Date', headers)
            self.assertIn('Skills', headers)
            self.assertIn('Achievements', headers)

    def test_year_one_has_no_semester_or_bits_scores(self):
        result, records = self.run_import({'Ticket No': 'T-1', 'Course Year': 1,
                                          'Semester': None, 'Training Marks': 68, 'Score Safety': 9})
        self.assertEqual(result['success_count'], 1)
        self.assertEqual(records[0]['record_type'], 'year_one')
        self.assertIsNone(records[0]['semester'])
        self.assertNotIn('bits_cgpa', records[0])
        self.assertNotIn('score_bits_attendance', records[0])

    def test_year_semester_mismatch_and_year_one_bits_are_rejected(self):
        for row in ({'Course Year': 1, 'Semester': 1},
                    {'Course Year': 1, 'Semester': None, 'BITS CGPA': 8},
                    {'Course Year': 1, 'Semester': None, 'Score BITS Attendance': 9},
                    {'Course Year': 2, 'Semester': 3},
                    {'Course Year': 6, 'Semester': 7}):
            result, records = self.run_import({'Ticket No': 'T-1', **row})
            self.assertEqual(records, [])
            self.assertEqual(len(result['error_rows']), 1)

    def test_year_one_never_writes_semester_tables_and_preserves_rotation(self):
        import json
        connection = Mock()
        cursor = connection.cursor.return_value
        cursor.fetchone.side_effect = [(1,), (json.dumps({'department': 'Production', 'skills': ['Safety']}),)]
        with patch('models.evaluations.lifecycle.get_db_connection', return_value=connection):
            count = bulk_upsert_evaluations([{'record_type': 'year_one', 'student_id': 1, 'semester': None,
                                             'training_marks': 68, 'semester_status': 'completed'}])
        cursor.executemany.assert_not_called()
        self.assertFalse(any('student_evaluations' in call.args[0] for call in cursor.execute.call_args_list))
        sql, params = cursor.execute.call_args.args
        self.assertIn('student_year_one_training', sql)
        self.assertEqual(json.loads(params[3])['skills'], ['Safety'])
        self.assertEqual(count, 1)
        connection.commit.assert_called_once()

    def test_year_one_failure_rolls_back_mixed_upload(self):
        connection = Mock()
        cursor = connection.cursor.return_value
        cursor.fetchone.side_effect = [(1,), (1,), None]
        def execute(query, params):
            if 'INSERT INTO student_year_one_training' in query:
                raise RuntimeError('write failed')
        cursor.execute.side_effect = execute
        with patch('models.evaluations.lifecycle.get_db_connection', return_value=connection):
            with self.assertRaises(RuntimeError):
                bulk_upsert_evaluations([{'student_id': 1, 'semester': 1},
                                        {'student_id': 1, 'record_type': 'year_one', 'semester': None}])
        connection.rollback.assert_called_once()
        connection.commit.assert_not_called()
