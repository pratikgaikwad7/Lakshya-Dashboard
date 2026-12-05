from io import BytesIO
from unittest import TestCase
from unittest.mock import MagicMock, patch

import pandas as pd

from exceptions import ValidationError
from models.evaluation_workspace import build_workspace, student_stage
from models.evaluations.lifecycle import promote_student_semester, end_seventh_semester
from schemas.evaluations import validate_evaluation_scores
from services.excel.common import validate_score
from services.excel.evaluation_import import import_evaluations


class EvaluationLogicAuditTests(TestCase):
    def setUp(self):
        from schemas.evaluations import OJT_FIELDS
        annual = patch('models.evaluations.lifecycle.resolve_annual_marks', side_effect=lambda cursor, sid, sem, data, **kw: {field: data.get(field, 0) for field in ('training_marks', *OJT_FIELDS)})
        annual.start()
        self.addCleanup(annual.stop)

    def test_web_scores_reject_nonfinite_values(self):
        for value in ('nan', 'inf', '-inf'):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                validate_evaluation_scores({'training_marks': value})

    def test_excel_scores_reject_text_and_infinity(self):
        for value in ('abc', 'NaN', 'inf', float('inf')):
            self.assertIsNotNone(validate_score(value, 0, 100, 'Training')[1])
        self.assertEqual(validate_score(None, 0, 100, 'Training'), (0.0, None))
        self.assertEqual(validate_score(0, 0, 100, 'Training'), (0.0, None))

    def test_future_stage_has_no_students_or_pending_roster(self):
        student = dict(id=1, batch_year=2025, employee_name='Test', ticket_no='T1')
        record = dict(semester_status='ongoing', marks_saved_at=None)
        workspace = build_workspace([student], {1: {2: record}}, {}, 2025, 3)
        self.assertEqual(workspace['counts']['total'], 0)
        self.assertEqual(workspace['all_students'], [])
        self.assertEqual(workspace['students'], [])

    def test_saved_and_blank_enrolled_students_are_counted(self):
        student = dict(id=1, batch_year=2025, employee_name='Test', ticket_no='T1')
        record = dict(semester_status='ongoing', marks_saved_at=None)
        workspace = build_workspace([student], {1: {2: record}}, {}, 2025, 2)
        self.assertEqual(workspace['counts']['pending'], 1)

    def test_latest_record_wins_over_stale_ongoing_semester(self):
        self.assertEqual(student_stage({1: {'semester_status': 'ongoing'},
                                       7: {'semester_status': 'completed'}}), 7)

    def test_individual_promotion_and_completion_require_saved_marks(self):
        for operation, semester in ((promote_student_semester, 2), (end_seventh_semester, 7)):
            conn = MagicMock()
            cursor = conn.cursor.return_value
            cursor.fetchone.side_effect = [dict(status='active'),
                                          dict(id=10, semester=semester, marks_saved_at=None)]
            with patch('models.evaluations.lifecycle.get_db_connection', return_value=conn):
                success, message = operation(1)
            self.assertFalse(success)
            self.assertIn('marks', message)
            conn.commit.assert_not_called()
            self.assertFalse(any(call.args[0].lstrip().startswith(('INSERT', 'UPDATE'))
                                 for call in cursor.execute.call_args_list))

    def test_duplicate_upload_row_does_not_overwrite_first_row(self):
        rows = [{'Ticket No': 'T1', 'Course Year': 2, 'Semester': 1, 'Training Marks': score}
                for score in (80, 90)]
        with (patch('services.excel.evaluation_import.pd.read_excel', return_value=pd.DataFrame(rows)),
              patch('services.excel.evaluation_import.get_student_ticket_id_map', return_value={'T1': 1}),
              patch('services.excel.evaluation_import.bulk_upsert_evaluations', return_value=1) as save):
            result = import_evaluations(BytesIO())
        self.assertEqual(len(result['error_rows']), 1)
        self.assertEqual(len(save.call_args.args[0]), 1)
        self.assertEqual(save.call_args.args[0][0]['training_marks'], 80)

    def test_bulk_upload_cannot_reopen_completed_semesters(self):
        from models.evaluations.lifecycle import bulk_upsert_evaluations
        conn = MagicMock()
        cursor = conn.cursor.return_value
        with patch('models.evaluations.lifecycle.get_db_connection', return_value=conn):
            bulk_upsert_evaluations([dict(student_id=1, semester=2, semester_status='ongoing')])
        sql = cursor.executemany.call_args.args[0]
        self.assertNotIn('semester_status', sql.split('DO UPDATE SET')[1])

    def test_upload_never_creates_next_semester_even_with_legacy_completed_status(self):
        from models.evaluations.lifecycle import bulk_upsert_evaluations
        conn = MagicMock()
        cursor = conn.cursor.return_value
        cursor.fetchone.return_value = (42,)
        with patch('models.evaluations.lifecycle.get_db_connection', return_value=conn):
            bulk_upsert_evaluations([dict(student_id=1, semester=1, semester_status='completed')])
        self.assertFalse(any(call.args[0].lstrip().startswith('INSERT INTO student_evaluations') for call in cursor.execute.call_args_list))
        values = cursor.executemany.call_args.args[1]
        self.assertEqual(values[0][2], 'ongoing')

    def test_old_editor_redirects_first_year_without_creating_semester(self):
        from app import create_app
        from config import TestingConfig
        from models.user_model import User
        client = create_app(TestingConfig).test_client()
        with client.session_transaction() as session:
            session['_user_id'] = '1'
            session['_fresh'] = True
        user = User(dict(id=1, username='test', role='Admin', plant_location='PV_Pune'))
        student = dict(id=1, status='active', plant_location='PV_Pune')
        with (patch('models.user_model.get_user_by_id', return_value=user),
              patch('routes.evaluations.get_student_by_id', return_value=student),
              patch('routes.evaluations.get_student_active_evaluation', return_value=None),
              patch('routes.evaluations.get_student_last_evaluation', return_value=None),
              patch('routes.evaluations.create_initial_evaluation') as create):
            response = client.get('/evaluations/1')
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith('/evaluations/1/year-one'))
        create.assert_not_called()
