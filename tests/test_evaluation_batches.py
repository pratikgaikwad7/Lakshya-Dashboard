from unittest import TestCase
from unittest.mock import MagicMock, patch

from app import create_app
from config import TestingConfig
from models.user_model import User
from models.evaluation_batches import get_evaluation_batches
from models.evaluations.filters import _build_filter_conditions


def batch(year=2025, number=2, completed=False):
    return dict(batch_year=year, batch_no=number, student_count=185, active_count=185,
                dropped_count=0, programme_students=185, programme_completed=185 if completed else 0,
                academic_year=f'{year}–{str(year+1)[-2:]}', batch_label=f'Batch {number}',
                year_key=str(year), batch_key=str(number), completed=completed)


class EvaluationBatchNavigationTests(TestCase):
    def setUp(self):
        patcher = patch('routes.evaluations.get_batch_stages', return_value={2: dict(recorded=185, ongoing=185, completed=0)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def client(self, role='Admin'):
        app = create_app(TestingConfig)
        client = app.test_client()
        with client.session_transaction() as session:
            session['_user_id'] = '1'
            session['_fresh'] = True
        return client, User(dict(id=1, username='test', role=role, plant_location='PV_Pune'))

    def test_main_page_loads_summaries_without_student_rows_or_filter_queries(self):
        client, user = self.client()
        with (patch('models.user_model.get_user_by_id', return_value=user),
              patch('routes.evaluations.get_evaluation_batches', return_value=[batch(), batch(2020, 1, True)]),
              patch('routes.evaluations.get_filtered_students_for_eval') as records,
              patch('routes.evaluations.get_filter_options') as options):
            response = client.get('/evaluations')
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn('Ongoing Batches', html)
        self.assertIn('Completed Batches', html)
        self.assertIn('/evaluations/batches/2025/2', html)
        self.assertNotIn('evaluation-data-grid', html)
        records.assert_not_called()
        options.assert_not_called()

    def test_detail_queries_only_route_cohort_and_keeps_search_filters(self):
        client, user = self.client()
        with (patch('models.user_model.get_user_by_id', return_value=user),
              patch('routes.evaluations.get_evaluation_batches', return_value=[batch()]),
              patch('routes.evaluations.get_filtered_students_for_eval', return_value=[]) as records,
              patch('routes.evaluations.get_filter_options', return_value={'locations': ['PV_Pune', 'CV_Jamshedpur']}),
              patch('routes.evaluations.get_distinct_semesters', return_value=[1, 2]),
              patch('routes.evaluations.get_gender_options', return_value=['Male'])):
            response = client.get('/evaluations/batches/2025/2?employee_name=Demo&ticket_no=T-1&semester=2&semester_status=ongoing&year=2023&batch_no=1&location=PV_Pune')
        self.assertEqual(response.status_code, 200)
        filters = records.call_args.args[0]
        self.assertEqual((filters['cohort_year'], filters['cohort_batch']), (2025, 2))
        self.assertEqual((filters['year'], filters['batch_no']), ('2025', '2'))
        self.assertEqual(filters['employee_name'], 'Demo')
        self.assertEqual(filters['semester_status'], 'ongoing')
        self.assertEqual(filters['plant_location'], 'PV_Pune')
        html = response.get_data(as_text=True)
        self.assertIn('evaluationFilterForm', html)
        self.assertIn('/evaluations/upload-excel?batch=2025&amp;batch_no=2&amp;stage=2&amp;show=all', html)
        self.assertIn('action="/evaluations/batches/2025/2"', html)
        self.assertIn('Reset filters', html)
        self.assertIn('name="location"', html)
        self.assertIn('value="PV_Pune" selected>PV Pune</option>', html)
        self.assertIn('value="CV_Jamshedpur" >CV Jamshedpur</option>', html)

    def test_plant_filter_cannot_override_coordinator_scope(self):
        client, user = self.client('SDC Coordinator')
        with (patch('models.user_model.get_user_by_id', return_value=user),
              patch('routes.evaluations.get_evaluation_batches', return_value=[batch()]),
              patch('routes.evaluations.get_year_one_students', return_value=[]) as records,
              patch('routes.evaluations.get_filter_options', return_value={'locations': ['PV_Pune']}) as options,
              patch('routes.evaluations.get_distinct_semesters', return_value=[]),
              patch('routes.evaluations.get_gender_options', return_value=[])):
            response = client.get('/evaluations/batches/2025/2?stage=0&location=CV_Jamshedpur')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(records.call_args.args[0]['plant_location'], 'PV_Pune')
        options.assert_called_once_with(plant_location_restriction='PV_Pune')
        html = response.get_data(as_text=True)
        self.assertIn('data-auto-filter disabled', html)
        self.assertIn('<input type="hidden" name="location" value="PV_Pune">', html)

    def test_cohort_scope_is_in_sql_even_for_missing_year_or_batch(self):
        conditions, params = _build_filter_conditions({'cohort_year': 2025, 'cohort_batch': 2})
        self.assertIn('s.batch_year = %s', conditions)
        self.assertIn('s.batch_no = %s', conditions)
        self.assertEqual(params, [2025, 2])
        conditions, params = _build_filter_conditions({'cohort_year': None, 'cohort_batch': None})
        self.assertIn('s.batch_year IS NULL', conditions)
        self.assertIn('s.batch_no IS NULL', conditions)
        self.assertEqual(params, [])

    def test_sdc_summaries_and_detail_are_plant_scoped(self):
        client, user = self.client('SDC Coordinator')
        with patch('models.user_model.get_user_by_id', return_value=user), patch('routes.evaluations.get_evaluation_batches', return_value=[]) as summaries:
            response = client.get('/evaluations')
            self.assertEqual(response.status_code, 200)
            summaries.assert_called_with('PV_Pune')
            response = client.get('/evaluations/batches/2023/1')
        self.assertEqual(response.status_code, 404)

    def test_saved_cohort_link_redirects_with_search_preserved(self):
        client, user = self.client()
        with patch('models.user_model.get_user_by_id', return_value=user), patch('routes.evaluations.get_evaluation_batches', return_value=[batch()]):
            response = client.get('/evaluations?year=2025&batch_no=2&ticket_no=T-1')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/evaluations/batches/2025/2', response.location)
        self.assertIn('ticket_no=T-1', response.location)

    def test_summary_counts_students_once_and_classifies_completion(self):
        conn = MagicMock()
        conn.__enter__.return_value = conn
        cursor = conn.cursor.return_value.__enter__.return_value
        rows = [batch(), batch(2020, 1, True)]
        cursor.fetchall.return_value = rows
        with patch('models.evaluation_batches.get_db_connection', return_value=conn):
            result = get_evaluation_batches('PV_Pune')
        sql, params = cursor.execute.call_args.args
        self.assertIn('SELECT DISTINCT student_id', sql)
        self.assertIn('GROUP BY s.batch_year, s.batch_no', sql)
        self.assertIn('WHERE s.plant_location = %s', sql)
        self.assertEqual(params, ('PV_Pune',))
        self.assertFalse(result[0]['completed'])
        self.assertTrue(result[1]['completed'])

    def test_empty_landing_page_shows_selected_tab_only(self):
        client, user = self.client()
        with patch('models.user_model.get_user_by_id', return_value=user), patch('routes.evaluations.get_evaluation_batches', return_value=[]):
            ongoing = client.get('/evaluations').get_data(as_text=True)
            completed = client.get('/evaluations?tab=completed').get_data(as_text=True)
        self.assertIn('No ongoing batches', ongoing)
        self.assertNotIn('No completed batches', ongoing)
        self.assertIn('No completed batches', completed)
        self.assertNotIn('No ongoing batches', completed)
        self.assertNotIn('Choose a batch to view evaluations', ongoing)

    def test_year_one_table_uses_separate_marks_and_editor(self):
        client, user = self.client()
        student = dict(id=186, employee_name='Test Trainee', gender='Male', student_status='active',
                       semester=None, semester_status='ongoing', plant_location='PV_Pune',
                       department=None, bits_stream='Smart Engineering', training_marks=76,
                       year_one_scores='{"score_attendance": 8, "score_safety": 9}', marks_saved_at='2026-11-23')
        with (patch('models.user_model.get_user_by_id', return_value=user),
              patch('routes.evaluations.get_evaluation_batches', return_value=[batch()]),
              patch('routes.evaluations.get_year_one_students', return_value=[student]) as year_one,
              patch('routes.evaluations.get_filtered_students_for_eval') as semesters,
              patch('routes.evaluations.get_filter_options', return_value={}),
              patch('routes.evaluations.get_distinct_semesters', return_value=[]),
              patch('routes.evaluations.get_gender_options', return_value=[])):
            response = client.get('/evaluations/batches/2025/2?stage=0')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('Training (100)', html)
        self.assertIn('OJT (100)', html)
        self.assertIn('/evaluations/186/year-one', html)
        self.assertNotIn('BITS CGPA (30)', html)
        self.assertIn('76.0', html)
        self.assertIn('18.89', html)
        self.assertIn('>PV Pune</div>', html)
        self.assertNotIn('>PV_Pune<', html)
        semesters.assert_not_called()
        self.assertEqual(year_one.call_args.args[0]['selected_stage'], 0)

    def test_stage_query_excludes_students_who_have_not_reached_the_semester(self):
        from models.evaluations.queries import get_filtered_students_for_eval
        connection = MagicMock()
        cursor = connection.cursor.return_value
        cursor.fetchall.return_value = []
        with patch('models.evaluations.queries.get_db_connection', return_value=connection):
            get_filtered_students_for_eval({'cohort_year': 2025, 'cohort_batch': 2,
                                           'selected_stage': 3, 'semester': '3'})
        sql, values = cursor.execute.call_args.args
        self.assertIn('LEFT JOIN student_evaluations e', sql)
        self.assertIn('AND e.semester = %s', sql)
        self.assertIn('e.student_id IS NOT NULL', sql)
        self.assertEqual(values, (3, 2025, 2))
        self.assertNotIn('WHERE e.semester', sql)

    def test_year_one_editor_does_not_initialize_a_semester(self):
        client, user = self.client()
        student = dict(id=186, employee_name='Test Trainee', ticket_no='T-186', status='active', plant_location='PV_Pune')
        with (patch('models.user_model.get_user_by_id', return_value=user),
              patch('routes.evaluations.get_student_by_id', return_value=student),
              patch('routes.evaluations.get_year_one_training', return_value=None),
              patch('routes.evaluations.get_student_all_evaluations_list', return_value=[]),
              patch('routes.evaluations.create_initial_evaluation') as create):
            response = client.get('/evaluations/186/year-one')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('Edit Year 1', html)
        self.assertIn('name="training_marks"', html)
        self.assertNotIn('name="bits_cgpa"', html)
        self.assertNotIn('name="score_bits_attendance"', html)
        create.assert_not_called()


    def test_raw_cgpa_visible_while_annual_marks_are_pending(self):
        client, user = self.client()
        student = dict(id=1,employee_name='CGPA Student',gender='Male',student_status='active',
                       semester=1,semester_status='ongoing',bits_cgpa=6.41,bits_saved_at='2026-12-05',
                       marks_saved_at=None,annual_marks_saved_at=None,training_marks=0)
        with (patch('models.user_model.get_user_by_id',return_value=user),
              patch('routes.evaluations.get_evaluation_batches',return_value=[batch()]),
              patch('routes.evaluations.get_filtered_students_for_eval',return_value=[student]),
              patch('routes.evaluations.get_filter_options',return_value={}),
              patch('routes.evaluations.get_distinct_semesters',return_value=[]),
              patch('routes.evaluations.get_gender_options',return_value=[])):
            html=client.get('/evaluations/batches/2025/2?stage=1').get_data(as_text=True)
        self.assertIn('BITS CGPA (10)',html)
        self.assertIn('Annual Training (100)',html)
        self.assertIn('Annual OJT (100)',html)
        self.assertIn('6.41',html)
        self.assertNotIn('19.23',html)
        self.assertIsNone(student['marks_saved_at'])

    def test_raw_components_and_saved_zero_cgpa_are_shown(self):
        client, user = self.client()
        student = dict(id=1,employee_name='Raw Student',gender='Male',student_status='active',
                       semester=1,semester_status='ongoing',bits_cgpa=0,bits_saved_at='2026-12-05',
                       marks_saved_at=None,annual_marks_saved_at='2026-12-05',annual_training_saved=True,training_marks=75.66,
                       score_attendance=9.5,score_safety=8.25,calc_training_total=15.13,
                       calc_ojt_total=8.88,calc_bits_total=0)
        with (patch('models.user_model.get_user_by_id',return_value=user),
              patch('routes.evaluations.get_evaluation_batches',return_value=[batch()]),
              patch('routes.evaluations.get_filtered_students_for_eval',return_value=[student]),
              patch('routes.evaluations.get_filter_options',return_value={}),
              patch('routes.evaluations.get_distinct_semesters',return_value=[]),
              patch('routes.evaluations.get_gender_options',return_value=[])):
            html=client.get('/evaluations/batches/2025/2?stage=1').get_data(as_text=True)
        self.assertIn('75.66',html)
        self.assertIn('17.75',html)
        self.assertIn('text-purple-700">0.0</span>',html)
        self.assertNotIn('15.13',html)
        self.assertNotIn('8.88',html)

    def test_ojt_only_annual_record_does_not_display_unsupplied_training_as_zero(self):
        client, user = self.client()
        student = dict(id=1,employee_name='OJT Student',gender='Male',student_status='active',
                       semester=1,semester_status='ongoing',bits_cgpa=6.41,bits_saved_at='2026-12-05',
                       marks_saved_at=None,annual_marks_saved_at='2026-12-05',annual_training_saved=False,
                       training_marks=0,score_attendance=9,score_safety=8)
        with (patch('models.user_model.get_user_by_id',return_value=user),
              patch('routes.evaluations.get_evaluation_batches',return_value=[batch()]),
              patch('routes.evaluations.get_filtered_students_for_eval',return_value=[student]),
              patch('routes.evaluations.get_filter_options',return_value={}),
              patch('routes.evaluations.get_distinct_semesters',return_value=[]),
              patch('routes.evaluations.get_gender_options',return_value=[])):
            html=client.get('/evaluations/batches/2025/2?stage=1').get_data(as_text=True)
        self.assertIn('text-amber-700">—</span>',html)
        self.assertIn('text-blue-700">17.0</span>',html)
        self.assertIn('6.41',html)
