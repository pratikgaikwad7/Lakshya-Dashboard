from unittest import TestCase
from unittest.mock import MagicMock, patch

from app import create_app
from config import TestingConfig
from models.user_model import User
from models.students.repository import get_all_students


def batch(year=2025, number=2, completed=False):
    return dict(batch_year=year, batch_no=number, student_count=12,
                academic_year=f'{year}–{str(year + 1)[-2:]}', batch_label=f'Batch {number}',
                year_key=str(year), batch_key=str(number), completed=completed)


class StudentBatchNavigationTests(TestCase):
    def setUp(self):
        self.client = create_app(TestingConfig).test_client()
        with self.client.session_transaction() as session:
            session['_user_id'] = '1'
            session['_fresh'] = True
        self.user = User(dict(id=1, username='test', role='Admin', plant_location='PV_Pune'))
        user_patch = patch('models.user_model.get_user_by_id', return_value=self.user)
        user_patch.start()
        self.addCleanup(user_patch.stop)

    def test_landing_groups_batches_without_loading_students(self):
        with patch('routes.students.get_evaluation_batches', return_value=[batch(), batch(2020, 1, True)]), patch('routes.students.list_students') as records:
            html = self.client.get('/students').get_data(as_text=True)
            self.assertIn('Ongoing Batches', html)
            self.assertIn('Completed Batches', html)
            self.assertIn('/students/batches/2025/2', html)
            self.assertNotIn('/students/batches/2020/1', html)
            html = self.client.get('/students?tab=completed').get_data(as_text=True)
            self.assertIn('/students/batches/2020/1', html)
            self.assertNotIn('/students/batches/2025/2', html)
            records.assert_not_called()

    def test_detail_has_locked_scope_and_filters(self):
        with patch('routes.students.get_evaluation_batches', return_value=[batch()]):
            response = self.client.get('/students/batches/2025/2')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('data-cohort-year="2025" data-cohort-batch="2"', html)
        self.assertIn('studentFilterSidebar', html)
        self.assertIn('Change batch', html)

    def test_saved_links_preserve_search(self):
        with patch('routes.students.get_evaluation_batches', return_value=[batch()]):
            response = self.client.get('/students?year=2025&batch_no=2&ticket_no=T-1')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/students/batches/2025/2?ticket_no=T-1', response.location)

    def test_sdc_detail_and_summary_are_plant_scoped(self):
        self.user.role = 'SDC Coordinator'
        with patch('routes.students.get_evaluation_batches', return_value=[]) as summaries:
            self.assertEqual(self.client.get('/students').status_code, 200)
            summaries.assert_called_with('PV_Pune')
            self.assertEqual(self.client.get('/students/batches/2025/2').status_code, 404)

    def test_api_keeps_scope_when_filters_reset_or_conflict(self):
        with patch('services.student_service.get_all_students', return_value=[]) as records:
            response = self.client.get('/api/students?cohort_year=2025&cohort_batch=2&year=2020&batch_no=1&gender=Female')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(records.call_args.args[0], dict(cohort_year=2025, cohort_batch=2, gender='Female'))
            self.client.get('/api/students?cohort_year=unassigned&cohort_batch=unassigned')
            self.assertEqual(records.call_args.args[0], dict(cohort_year=None, cohort_batch=None))
            self.user.role = 'SDC Coordinator'
            self.client.get('/api/students?cohort_year=2025&cohort_batch=2&location=CV_Lucknow')
            self.assertEqual(records.call_args.args[0]['plant_location'], 'PV_Pune')
        self.assertEqual(self.client.get('/api/students?cohort_year=2025').status_code, 400)

    def test_repository_handles_missing_batch_without_leaking_other_students(self):
        conn = MagicMock()
        with patch('models.students.repository.get_db_connection', return_value=conn):
            get_all_students(dict(cohort_year=None, cohort_batch=None))
        query, params = conn.cursor.return_value.execute.call_args.args
        self.assertIn('AND batch_year IS NULL', query)
        self.assertIn('AND batch_no IS NULL', query)
        self.assertEqual(params, ())

    def test_all_students_keeps_add_and_upload_available_for_empty_registry(self):
        response = self.client.get('/students/all')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Upload Excel', response.get_data(as_text=True))
        self.assertNotIn('data-cohort-year=', response.get_data(as_text=True))
