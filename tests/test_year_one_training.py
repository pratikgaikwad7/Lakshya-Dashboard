from datetime import datetime
from unittest import TestCase
from unittest.mock import Mock, patch

from app import create_app
from config import TestingConfig
from exceptions import ConflictError, ValidationError
from models.user_model import User
from models.year_one_training import YEAR_ONE_FIELDS, validate_year_one_training, save_year_one_training


class YearOneTrainingTests(TestCase):
    def form(self):
        return dict(training_marks='76', status='ongoing', revision='0',
                    start_date='2026-07-01', end_date='2026-09-30',
                    skills='Safety\nQuality', achievements='Completed training',
                    **{field: '8' for field in YEAR_ONE_FIELDS})

    def test_validates_nine_ojt_fields_without_bits(self):
        form = self.form()
        form['bits_cgpa'] = '9'
        form['score_bits_attendance'] = '10'
        training, scores, rotation, status = validate_year_one_training(form)
        self.assertEqual(training, 76)
        self.assertEqual(len(scores), 9)
        self.assertNotIn('score_bits_attendance', scores)
        self.assertEqual(rotation['skills'], ['Safety', 'Quality'])

    def test_rejects_invalid_marks_and_dates(self):
        for changes in ({'training_marks': '101'}, {'training_marks': 'nan'},
                        {'score_safety': '-1'},
                        {'end_date': '2026-06-01'}):
            with self.assertRaises(ValidationError):
                validate_year_one_training({**self.form(), **changes})

    def test_save_is_separate_and_committed(self):
        app = create_app(TestingConfig)
        connection = Mock()
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        cursor = Mock()
        cursor.__enter__ = Mock(return_value=cursor)
        cursor.__exit__ = Mock(return_value=False)
        connection.cursor.return_value = cursor
        cursor.fetchone.side_effect = [{'plant_location': 'PV_Pune', 'status': 'active'}, None]
        with app.test_request_context(), patch('models.year_one_training.get_db_connection', return_value=connection), patch('models.year_one_training.authorize_student_plant'):
            save_year_one_training(79, self.form())
        connection.commit.assert_called_once()
        sql, values = cursor.execute.call_args.args
        self.assertIn('student_year_one_training', sql)
        self.assertNotIn('student_evaluations', sql)
        self.assertEqual(values[0], 79)

    def test_profile_renders_saved_year_one_without_bits(self):
        app = create_app(TestingConfig)
        client = app.test_client()
        with client.session_transaction() as session:
            session['_user_id'] = '1'
            session['_fresh'] = True
        admin = User({'id': 1, 'username': 'admin', 'role': 'Admin', 'plant_location': None})
        student = {'id': 79, 'employee_name': 'Test Trainee', 'status': 'active', 'plant_location': 'PV_Pune'}
        training, scores, rotation, status = validate_year_one_training(self.form())
        rotation['days'] = 92
        record = dict(training_marks=training, scores=scores, rotation=rotation, status=status,
                      updated_at=datetime(2026, 11, 16), revision=1, ojt_marks=72)
        with (patch('models.user_model.get_user_by_id', return_value=admin),
              patch('routes.evaluations.get_student_by_id', return_value=student),
              patch('routes.evaluations.get_year_one_training', return_value=record),
              patch('routes.evaluations.get_student_evaluation_history', return_value=[])):
            response = client.get('/evaluations/79/profile')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        year = html.split('id="yearTrainingRecord"', 1)[1].split('id="yearRecordMessage"', 1)[0]
        self.assertIn('76.0', year)
        self.assertIn('72', year)
        self.assertIn('Quality', year)
        self.assertIn('92 days', year)
        self.assertNotIn('BITS', year)
