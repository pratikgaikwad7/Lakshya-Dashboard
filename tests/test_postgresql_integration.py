"""Real PostgreSQL regression checks; never point this suite at an application DB.

Run only against an expendable database named lakshya_test_* by setting
LAKSHYA_TEST_DATABASE_URL. Each test clears the application tables there.
"""
import os
import unittest
from decimal import Decimal
from unittest.mock import patch

from psycopg.conninfo import conninfo_to_dict
from psycopg.errors import CheckViolation, UniqueViolation

from exceptions import ConflictError, ValidationError
from models.annual_training import get_annual_training, resolve_annual_marks, sync_annual_marks
from models.db import get_db_connection
from models.evaluation_workspace import get_workspace, promote_batch_stage
from models.evaluations.lifecycle import bulk_upsert_evaluations, promote_student_semester
from models.student_placements import get_placements
from models.students.repository import add_student, get_all_students
from models.user_model import check_user_login, ensure_admin_user
from models.year_one_training import YEAR_ONE_FIELDS, get_year_one_training
from schemas.evaluations import OJT_FIELDS


@unittest.skipUnless(os.getenv('LAKSHYA_TEST_DATABASE_URL'), 'isolated PostgreSQL test URL not set')
class PostgreSQLIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        url = os.environ['LAKSHYA_TEST_DATABASE_URL']
        name = conninfo_to_dict(url).get('dbname', '')
        if not name.startswith('lakshya_test_'):
            raise RuntimeError('Integration tests require an expendable lakshya_test_* database.')
        cls.environment = patch.dict(os.environ, {'DATABASE_URL': url})
        cls.environment.start()
        cls.addClassCleanup(cls.environment.stop)
        from models.database_schema import initialize_database
        initialize_database()
        initialize_database()  # The fresh baseline must also be safe to rerun.

    def setUp(self):
        with get_db_connection() as conn, conn.cursor() as cursor:
            cursor.execute('TRUNCATE students, users RESTART IDENTITY CASCADE')

    def student(self, ticket='PG-1', **values):
        return add_student({
            'first_name': 'Trainee', 'ticket_no': ticket, 'gender': 'Male',
            'mobile_no': '', 'batch_year': 2025, 'batch_no': 2,
            'plant_location': 'Pune PV', **values,
        })

    def rows(self, query, params=()):
        with get_db_connection() as conn, conn.cursor(dictionary=True) as cursor:
            cursor.execute(query, params)
            return cursor.fetchall()

    def year_one(self, student_id):
        return {'student_id': student_id, 'record_type': 'year_one', 'semester': None,
                'training_marks': 76, **{field: 7.5 for field in YEAR_ONE_FIELDS},
                'placement': {'department': 'Production', 'skills': ['Safety'],
                              'achievements': ['Training completed']}}

    def annual(self, student_id, semester=1, **values):
        return {'student_id': student_id, 'semester': semester, 'training_marks': 76,
                'bits_cgpa': 6.98, **{field: 7.5 for field in OJT_FIELDS}, **values}

    def test_student_returning_search_and_duplicate_ticket(self):
        student_id = self.student()
        self.assertIsInstance(student_id, int)
        self.assertEqual(self.rows('SELECT * FROM student_evaluations'), [])
        self.assertEqual(self.rows('SELECT * FROM student_year_one_training'), [])
        self.assertEqual(get_all_students({'employee_name': 'trainee'})[0]['id'], student_id)
        with self.assertRaises(UniqueViolation):
            self.student('pg-1')
        self.assertEqual(len(self.rows('SELECT id FROM students')), 1)

    def test_bootstrap_idempotence_case_insensitive_login_and_hash(self):
        self.assertTrue(ensure_admin_user('PgAdmin', 'strong-test-password'))
        self.assertFalse(ensure_admin_user('pgadmin', 'different-test-password'))
        self.assertIsNotNone(check_user_login('PGADMIN', 'strong-test-password'))
        self.assertIsNone(check_user_login('PgAdmin', 'different-test-password'))
        self.assertNotEqual(self.rows('SELECT password FROM users')[0]['password'], 'strong-test-password')

    def test_year_one_json_and_explicit_sequential_promotion(self):
        student_id = self.student()
        with self.assertRaises(ValidationError):
            promote_batch_stage(2025, 0, batch_no=2)
        bulk_upsert_evaluations([self.year_one(student_id)])
        record = get_year_one_training(student_id)
        self.assertEqual(record['rotation']['skills'], ['Safety'])
        self.assertEqual(record['ojt_marks'], 67.5)
        self.assertEqual(self.rows('SELECT * FROM student_evaluations'), [])
        self.assertEqual(promote_batch_stage(2025, 0, batch_no=2)['promoted'], 1)
        semesters = self.rows('SELECT semester, semester_status, marks_saved_at FROM student_evaluations')
        self.assertEqual(semesters, [{'semester': 1, 'semester_status': 'ongoing', 'marks_saved_at': None}])
        self.assertFalse(promote_student_semester(student_id)[0])
        self.assertEqual(promote_batch_stage(2025, 6, batch_no=2)['promoted'], 0)
        self.assertEqual(self.rows('SELECT semester FROM student_evaluations'), [{'semester': 1}])
        self.assertEqual(get_workspace(batch=2025, batch_no=2, stage=3)['counts']['total'], 0)

    def test_annual_projection_fractional_totals_and_bits_independence(self):
        student_id = self.student()
        bulk_upsert_evaluations([self.annual(student_id)])
        first = self.rows('SELECT * FROM student_evaluations')[0]
        self.assertIsNotNone(first['bits_saved_at'])
        self.assertEqual(first['calc_training_total'], Decimal('15.20'))
        self.assertEqual(first['calc_ojt_total'], Decimal('37.50'))
        self.assertEqual(first['calc_bits_total'], Decimal('20.94'))
        self.assertEqual(first['calc_grand_total'], Decimal('73.64'))
        self.assertTrue(promote_student_semester(student_id)[0])
        records = self.rows('SELECT * FROM student_evaluations ORDER BY semester')
        self.assertEqual(records[1]['score_attendance'], Decimal('7.50'))
        self.assertIsNone(records[1]['marks_saved_at'])
        self.assertIsNone(records[1]['bits_saved_at'])
        self.assertEqual(records[1]['bits_cgpa'], Decimal('0'))
        bulk_upsert_evaluations([{'student_id': student_id, 'semester': 2, 'annual_submitted': False,
                                 'bits_cgpa': 8.5, 'bits_submitted': True}])
        annual = get_annual_training(student_id, 2)
        with get_db_connection() as conn, conn.cursor() as cursor:
            cursor.execute('SELECT id FROM students WHERE id=%s FOR UPDATE', (student_id,))
            resolve_annual_marks(cursor, student_id, 2,
                                 {'training_marks': 90, **{field: 8.25 for field in OJT_FIELDS}},
                                 allow_update=True, revision=annual['revision'])
            sync_annual_marks(cursor, student_id, 2)
        updated = self.rows('SELECT * FROM student_evaluations ORDER BY semester')
        self.assertEqual([row['training_marks'] for row in updated], [Decimal('90'), Decimal('90')])
        self.assertEqual([row['bits_cgpa'] for row in updated], [Decimal('6.98'), Decimal('8.50')])
        self.assertEqual(updated[0]['marks_saved_at'], records[0]['marks_saved_at'])
        self.assertEqual(updated[0]['updated_at'], records[0]['updated_at'])
        self.assertEqual(updated[0]['semester_status'], 'completed')
        with self.assertRaises(ConflictError):
            with get_db_connection() as conn, conn.cursor() as cursor:
                resolve_annual_marks(cursor, student_id, 2, self.annual(student_id),
                                     allow_update=True, revision=annual['revision'])

    def test_json_placement_upsert_historical_status_and_atomic_failure(self):
        student_id = self.student()
        bulk_upsert_evaluations([self.annual(student_id, placement={
            'department': 'Production', 'skills': ['Safety'], 'achievements': []})])
        self.assertTrue(promote_student_semester(student_id)[0])
        bulk_upsert_evaluations([self.annual(student_id, placement={'department': 'Quality'})])
        placement = get_placements(student_id)[1]
        self.assertEqual(placement['department'], 'Quality')
        self.assertEqual(placement['skills'], ['Safety'])
        self.assertEqual(placement['achievements'], [])
        self.assertEqual(placement['revision'], 2)
        self.assertEqual(self.rows('SELECT semester_status FROM student_evaluations WHERE semester=1')[0]['semester_status'], 'completed')
        other_id = self.student('PG-2')
        broken = self.year_one(other_id)
        broken['placement'] = {'start_date': '2026-10-01', 'end_date': '2026-01-01'}
        with self.assertRaises(ValidationError):
            bulk_upsert_evaluations([self.annual(other_id), broken])
        self.assertEqual(self.rows('SELECT * FROM student_evaluations WHERE student_id=%s', (other_id,)), [])
        self.assertEqual(self.rows('SELECT * FROM student_annual_training WHERE student_id=%s', (other_id,)), [])

    def test_aggregates_empty_and_completed_histogram_and_plant_scope(self):
        from models.evaluation_batches import get_batch_stages, get_evaluation_batches
        from models.evaluations.analytics import get_evaluation_dashboard_stats, get_performance_distribution
        self.assertEqual(get_evaluation_batches(), [])
        self.assertEqual(get_evaluation_dashboard_stats({})['summary']['total'], 0)
        for kind in ('all', 'training', 'ojt', 'bits'):
            self.assertTrue(all(row['count'] == 0 for row in get_performance_distribution({}, kind)))
        student_id = self.student()
        self.student('OTHER-PLANT', plant_location='Pune CV')
        bulk_upsert_evaluations([self.annual(student_id)])
        self.assertTrue(promote_student_semester(student_id)[0])
        self.assertEqual(get_evaluation_batches('PV_Pune')[0]['student_count'], 1)
        self.assertEqual(get_evaluation_dashboard_stats({'plant_location': 'PV_Pune'})['summary']['total'], 1)
        self.assertEqual(get_batch_stages(2025, 2, 'PV_Pune')[1]['completed'], 1)
        histogram = get_performance_distribution({'plant_location': 'PV_Pune'})
        self.assertEqual(next(row['count'] for row in histogram if row['range'] == '70-80'), 1)
        self.assertEqual(sum(row['count'] for row in histogram), 1)

    def test_complete_five_year_journey_keeps_four_annual_records(self):
        student_id = self.student()
        bulk_upsert_evaluations([self.year_one(student_id)])
        self.assertEqual(promote_batch_stage(2025, 0, batch_no=2)['promoted'], 1)
        for semester in range(1, 8):
            year = (semester - 1) // 2 + 2
            bulk_upsert_evaluations([self.annual(student_id, semester, training_marks=70 + year)])
            if semester < 7:
                self.assertTrue(promote_student_semester(student_id)[0])
        from models.evaluations.lifecycle import end_seventh_semester
        self.assertTrue(end_seventh_semester(student_id)[0])
        self.assertEqual([r['course_year'] for r in self.rows(
            'SELECT course_year FROM student_annual_training ORDER BY course_year')], [2, 3, 4, 5])
        semesters = self.rows('SELECT semester,semester_status,training_marks FROM student_evaluations ORDER BY semester')
        self.assertEqual(len(semesters), 7)
        self.assertTrue(all(r['semester_status'] == 'completed' for r in semesters))
        self.assertEqual([int(r['training_marks']) for r in semesters], [72, 72, 73, 73, 74, 74, 75])
        self.assertEqual(self.rows('SELECT training_marks FROM student_year_one_training')[0]['training_marks'], 76)

    def test_database_enforces_ranges_and_one_ongoing_semester(self):
        student_id = self.student()
        with self.assertRaises(CheckViolation):
            with get_db_connection() as conn, conn.cursor() as cursor:
                cursor.execute('INSERT INTO student_evaluations (student_id,semester,training_marks) VALUES (%s,1,101)', (student_id,))
        with get_db_connection() as conn, conn.cursor() as cursor:
            cursor.execute('INSERT INTO student_evaluations (student_id,semester) VALUES (%s,1)', (student_id,))
        with self.assertRaises(UniqueViolation):
            with get_db_connection() as conn, conn.cursor() as cursor:
                cursor.execute('INSERT INTO student_evaluations (student_id,semester) VALUES (%s,2)', (student_id,))


    def test_bits_only_midyear_promotion_defers_annual_until_year_end(self):
        from models.evaluations.lifecycle import upsert_evaluation_scores
        sid=self.student()
        bulk_upsert_evaluations([self.year_one(sid)])
        self.assertEqual(promote_batch_stage(2025,0,batch_no=2)['promoted'],1)
        success,_=upsert_evaluation_scores(sid,1,{'bits_cgpa':0,'annual_submitted':False})
        self.assertTrue(success)
        self.assertEqual(self.rows('SELECT * FROM student_annual_training'),[])
        self.assertEqual(get_workspace(batch=2025,batch_no=2,stage=1)['counts']['eligible'],1)
        self.assertEqual(promote_batch_stage(2025,1,batch_no=2)['promoted'],1)
        bulk_upsert_evaluations([{'student_id':sid,'semester':2,'annual_submitted':False,'bits_cgpa':8}])
        self.assertEqual(get_workspace(batch=2025,batch_no=2,stage=2)['counts']['eligible'],0)
        self.assertFalse(promote_student_semester(sid)[0])
        bulk_upsert_evaluations([self.annual(sid,2,bits_cgpa=8)])
        self.assertTrue(promote_student_semester(sid)[0])
        self.assertEqual(self.rows('SELECT semester FROM student_evaluations ORDER BY semester'),
                         [{'semester':1},{'semester':2},{'semester':3}])


    def test_registration_snapshot_is_year_one_history_without_saved_marks(self):
        from models.students.repository import get_student_by_id
        sid=self.student(reporting_manager='First Manager',department='First Department')
        registered=get_student_by_id(sid)
        self.assertEqual(registered['year_one_rotation']['reporting_manager'],'First Manager')
        self.assertIsNone(get_year_one_training(sid))
        self.assertEqual(get_workspace(batch=2025,batch_no=2,stage=0)['counts']['pending'],1)
        with get_db_connection() as conn,conn.cursor() as cursor:
            cursor.execute('UPDATE students SET reporting_manager=%s WHERE id=%s',('Later Manager',sid))
        bulk_upsert_evaluations([{'student_id':sid,'record_type':'year_one','training_marks':80,
                                  **{field:8 for field in YEAR_ONE_FIELDS}}])
        saved=get_year_one_training(sid)
        self.assertEqual(saved['rotation']['reporting_manager'],'First Manager')
        self.assertEqual(saved['rotation']['department'],'First Department')
        self.assertEqual(get_student_by_id(sid)['reporting_manager'],'Later Manager')


    def test_year_one_ojt_only_preserves_training_and_blocks_early_promotion(self):
        sid=self.student()
        record={'student_id':sid,'record_type':'year_one','training_marks':None,
                **{field:8 for field in YEAR_ONE_FIELDS}}
        bulk_upsert_evaluations([record])
        self.assertIsNone(get_year_one_training(sid)['training_marks'])
        self.assertEqual(get_workspace(batch=2025,batch_no=2,stage=0)['counts']['eligible'],0)
        with self.assertRaises(ValidationError):promote_batch_stage(2025,0,batch_no=2)
        bulk_upsert_evaluations([{**record,'training_marks':80}])
        self.assertEqual(get_workspace(batch=2025,batch_no=2,stage=0)['counts']['eligible'],1)
        bulk_upsert_evaluations([{**record,'score_attendance':9}])
        self.assertEqual(get_year_one_training(sid)['training_marks'],80)
