from datetime import datetime
from io import BytesIO
from unittest import TestCase
from unittest.mock import MagicMock, patch

import pandas as pd
from openpyxl import load_workbook

from app import create_app
from config import TestingConfig
from models.user_model import User
from models.evaluation_workspace import build_workspace, describe_student, promote_batch_stage, stage_info, _load_records
from services.excel.evaluation_import import import_evaluations


NOW = datetime(2026, 11, 16)


def trainee(number=1, batch=2025):
    return dict(id=number, ticket_no=f'T-{number}', employee_name=f'Student {number}',
                batch_year=batch, batch_no=1, plant_location='PV_Pune')


def semester(number, saved=True, status='ongoing'):
    return dict(semester=number, semester_status=status, marks_saved_at=NOW if saved else None)


class EvaluationWorkspaceTests(TestCase):
    def test_blank_record_is_remaining_and_saved_zero_counts_as_submitted(self):
        students = [trainee(1), trainee(2)]
        workspace = build_workspace(students, {1: {1: semester(1, False)}, 2: {1: semester(1)}}, {}, 2025, 1)
        self.assertEqual(workspace['counts'], dict(total=2, saved=1, pending=1, eligible=1))
        self.assertEqual([row['id'] for row in workspace['students']], [1])

    def test_year_one_ready_and_later_semester_is_not_eligible(self):
        student = trainee()
        year_one = dict(status='ongoing', updated_at=NOW)
        self.assertTrue(describe_student(student, 0, {}, year_one)['eligible'])
        detail = describe_student(student, 0, {1: semester(1)}, year_one)
        self.assertFalse(detail['eligible'])
        self.assertEqual(detail['reason'], 'Already in a later semester')

    def test_stage_mapping_crosses_year_boundaries(self):
        self.assertEqual([stage_info(i)['year'] for i in range(8)], [1, 2, 2, 3, 3, 4, 4, 5])
        workspace = build_workspace([trainee()], {}, {1: dict(status='ongoing', updated_at=NOW)})
        self.assertEqual(workspace['next_stage']['label'], 'Year 2 · Semester 1')

    def connection(self):
        conn = MagicMock()
        conn.__enter__.return_value = conn
        cursor = conn.cursor.return_value.__enter__.return_value
        return conn, cursor

    def test_year_one_promotion_waits_until_all_marks_are_saved(self):
        conn, cursor = self.connection()
        snapshot = ([trainee(1), trainee(2)], {}, {1: dict(status='ongoing', updated_at=NOW)})
        with patch('models.evaluation_workspace.get_db_connection', return_value=conn), patch('models.evaluation_workspace._load_records', return_value=snapshot) as load:
            from exceptions import ValidationError
            with self.assertRaises(ValidationError):
                promote_batch_stage(2025, 0, 'PV_Pune')
        load.assert_called_once_with(cursor, 'PV_Pune', 2025, lock=True)
        cursor.execute.assert_not_called()
        conn.commit.assert_not_called()
        conn.rollback.assert_called_once()

    def test_repeated_promotion_cannot_promote_twice(self):
        conn, cursor = self.connection()
        snapshot = ([trainee()], {1: {1: semester(1, False)}}, {1: dict(status='completed', updated_at=NOW)})
        with patch('models.evaluation_workspace.get_db_connection', return_value=conn), patch('models.evaluation_workspace._load_records', return_value=snapshot):
            result = promote_batch_stage(2025, 0)
        self.assertEqual(result['promoted'], 0)
        cursor.execute.assert_not_called()

    def test_semester_two_promotion_opens_year_three(self):
        conn, cursor = self.connection()
        snapshot = ([trainee()], {1: {2: semester(2)}}, {})
        with patch('models.evaluation_workspace.get_db_connection', return_value=conn), patch('models.evaluation_workspace._load_records', return_value=snapshot):
            result = promote_batch_stage(2025, 2)
        self.assertEqual(result['promoted'], 1)
        self.assertTrue(any(call.args[1] == (1, 3) for call in cursor.execute.call_args_list))

    def test_final_semester_completes_without_creating_semester_eight(self):
        conn, cursor = self.connection()
        snapshot = ([trainee()], {1: {7: semester(7)}}, {})
        with patch('models.evaluation_workspace.get_db_connection', return_value=conn), patch('models.evaluation_workspace._load_records', return_value=snapshot):
            result = promote_batch_stage(2025, 7)
        self.assertEqual(result['promoted'], 1)
        self.assertEqual(cursor.execute.call_count, 1)
        self.assertNotIn('INSERT', cursor.execute.call_args.args[0])

    def test_failed_insert_rolls_back_entire_promotion(self):
        conn, cursor = self.connection()
        cursor.execute.side_effect = RuntimeError('insert failed')
        snapshot = ([trainee()], {}, {1: dict(status='ongoing', updated_at=NOW)})
        with patch('models.evaluation_workspace.get_db_connection', return_value=conn), patch('models.evaluation_workspace._load_records', return_value=snapshot):
            with self.assertRaises(RuntimeError):
                promote_batch_stage(2025, 0)
        conn.rollback.assert_called_once()
        conn.commit.assert_not_called()

    def test_database_loading_applies_plant_and_batch_scope_before_loading_records(self):
        cursor = MagicMock()
        cursor.fetchall.return_value = []
        _load_records(cursor, 'PV_Pune', 2025, lock=True)
        sql, params = cursor.execute.call_args.args
        self.assertIn("status = 'active'", sql)
        self.assertIn('plant_location = %s', sql)
        self.assertIn('batch_year = %s', sql)
        self.assertIn('FOR UPDATE', sql)
        self.assertEqual(params, ('PV_Pune', 2025))

    def test_scoped_upload_rejects_other_batch_and_other_stage(self):
        frame = pd.DataFrame([{'Ticket No': 'T-1', 'Course Year': 1, 'Semester': None},
                              {'Ticket No': 'T-2', 'Course Year': 1, 'Semester': None},
                              {'Ticket No': 'T-1', 'Course Year': 2, 'Semester': 1}])
        with (patch('services.excel.evaluation_import.pd.read_excel', return_value=frame),
              patch('services.excel.evaluation_import.get_student_ticket_id_map', return_value={'T-1': 1, 'T-2': 2}),
              patch('services.excel.evaluation_import.bulk_upsert_evaluations', return_value=1) as save):
            result = import_evaluations(BytesIO(), allowed_student_ids={1}, expected_stage=0)
        self.assertEqual(len(result['error_rows']), 2)
        self.assertEqual(len(save.call_args.args[0]), 1)

    def client(self, role='Admin'):
        app = create_app(TestingConfig)
        client = app.test_client()
        with client.session_transaction() as session:
            session['_user_id'] = '1'
            session['_fresh'] = True
        user = User(dict(id=1, username='test', role=role, plant_location='PV_Pune'))
        return client, user

    def test_roster_contains_only_pending_students_and_correct_stage(self):
        client, user = self.client('SDC Coordinator')
        workspace = build_workspace([trainee(1), trainee(2)], {1: {1: semester(1, False)}, 2: {1: semester(1)}}, {}, 2025, 1)
        with patch('models.user_model.get_user_by_id', return_value=user), patch('routes.evaluations.get_workspace', return_value=workspace) as get:
            response = client.get('/evaluations/upload-excel/roster?batch=2025&stage=1')
        self.assertEqual(response.status_code, 200)
        get.assert_called_once_with('PV_Pune', 2025, 1, 'pending', 1)
        wb = load_workbook(BytesIO(response.data))
        data = list(wb['Evaluations'].values)
        self.assertEqual(len(data), 2)
        self.assertEqual(data[1][:4], ('T-1', 'Student 1', 2, 1))
        self.assertNotIn('Semester Status', data[0])

    def test_promote_route_obeys_plant_scope_and_read_only_role_denied(self):
        client, user = self.client('SDC Coordinator')
        with patch('models.user_model.get_user_by_id', return_value=user), patch('routes.evaluations.promote_batch_stage', return_value={'promoted': 1, 'skipped': {}}) as promote:
            response = client.post('/evaluations/upload-excel/promote', data={'batch': 2025, 'stage': 0})
        self.assertEqual(response.status_code, 303)
        promote.assert_called_once_with(2025, 0, 'PV_Pune')
        self.assertIn('stage=1', response.location)
        client, user = self.client('HR Head')
        with patch('models.user_model.get_user_by_id', return_value=user), patch('routes.evaluations.promote_batch_stage') as promote:
            response = client.post('/evaluations/upload-excel/promote', data={'batch': 2025, 'stage': 0})
        self.assertEqual(response.status_code, 403)
        promote.assert_not_called()

    def test_workspace_page_renders_empty_and_pending_states(self):
        client, user = self.client()
        for workspace in (build_workspace([], {}, {}), build_workspace([trainee()], {}, {})):
            with patch('models.user_model.get_user_by_id', return_value=user), patch('routes.evaluations.get_workspace', return_value=workspace):
                response = client.get('/evaluations/upload-excel')
            self.assertEqual(response.status_code, 200)
            self.assertIn('Active batches', response.get_data(as_text=True))

    def test_same_year_batches_have_separate_counts_and_rosters(self):
        first, second = trainee(1), trainee(2)
        second['batch_no'] = 2
        workspace = build_workspace([first, second], {}, {}, 2025, 0, batch_no='2')
        self.assertEqual(len(workspace['cohorts']), 2)
        self.assertEqual(workspace['selected_batch_no'], 2)
        self.assertEqual(workspace['counts']['total'], 1)
        self.assertEqual([row['id'] for row in workspace['all_students']], [2])

    def test_invalid_batch_number_is_rejected(self):
        from exceptions import NotFoundError
        with self.assertRaises(NotFoundError):
            build_workspace([trainee()], {}, {}, 2025, 0, batch_no='99')

    def test_promotion_cannot_combine_multiple_batch_numbers(self):
        from exceptions import ValidationError
        conn, cursor = self.connection()
        first, second = trainee(1), trainee(2)
        second['batch_no'] = 2
        snapshot = ([first, second], {}, {})
        with (patch('models.evaluation_workspace.get_db_connection', return_value=conn),
              patch('models.evaluation_workspace._load_records', return_value=snapshot)):
            with self.assertRaises(ValidationError):
                promote_batch_stage(2025, 0)
        conn.commit.assert_not_called()
        cursor.execute.assert_not_called()

    def test_promotion_only_changes_selected_batch_number(self):
        conn, cursor = self.connection()
        first, second = trainee(1), trainee(2)
        second['batch_no'] = 2
        snapshot = ([first, second], {}, {i: dict(status='ongoing', updated_at=NOW) for i in (1, 2)})
        with (patch('models.evaluation_workspace.get_db_connection', return_value=conn),
              patch('models.evaluation_workspace._load_records', return_value=snapshot)):
            result = promote_batch_stage(2025, 0, batch_no='2')
        self.assertEqual(result['promoted'], 1)
        self.assertTrue(any(call.args[1] == (2, 1) for call in cursor.execute.call_args_list))

    def test_roster_links_and_upload_form_keep_batch_number(self):
        client, user = self.client()
        second = trainee(2)
        second['batch_no'] = 2
        workspace = build_workspace([trainee(1), second], {}, {}, 2025, 0, batch_no='2')
        with (patch('models.user_model.get_user_by_id', return_value=user),
              patch('routes.evaluations.get_workspace', return_value=workspace) as get):
            response = client.get('/evaluations/upload-excel?batch=2025&batch_no=2&stage=0')
        self.assertEqual(response.status_code, 200)
        get.assert_called_once_with(None, 2025, 0, 'pending', 1, batch_no='2')
        html = response.get_data(as_text=True)
        self.assertIn('name="batch_no" value="2"', html)
        self.assertIn('batch_no=2', html)

    def test_scoped_upload_hides_other_batches_and_stage_picker(self):
        client, user = self.client()
        students = [trainee(1), trainee(2, 2023)]
        for stage in (1, 3):
            records = {1: {stage: semester(stage)}}
            workspace = build_workspace(students, records, {}, 2025, stage, show='all', batch_no='1')
            with (patch('models.user_model.get_user_by_id', return_value=user),
                  patch('routes.evaluations.get_workspace', return_value=workspace)):
                response = client.get(f'/evaluations/upload-excel?batch=2025&batch_no=1&stage={stage}&show=all')
            self.assertEqual(response.status_code, 200)
            html = response.get_data(as_text=True)
            self.assertNotIn('Choose a batch', html)
            self.assertNotIn('2023–24', html)
            self.assertNotIn('data-workspace-filter', html)
            self.assertIn(f'name="stage" value="{stage}"', html)
            self.assertIn(f'Year {stage_info(stage)["year"]} · Semester {stage}', html)
            self.assertIn(f'/evaluations/batches/2025/1?stage={stage}', html)

    def test_all_students_advance_exactly_one_semester(self):
        conn, cursor = self.connection()
        snapshot = ([trainee(1), trainee(2)],
                    {i: {3: semester(3)} for i in (1, 2)}, {})
        with (patch('models.evaluation_workspace.get_db_connection', return_value=conn),
              patch('models.evaluation_workspace._load_records', return_value=snapshot)):
            result = promote_batch_stage(2025, 3, batch_no='1')
        self.assertEqual(result['promoted'], 2)
        inserts = [call.args[1] for call in cursor.execute.call_args_list if call.args[0].startswith('INSERT')]
        self.assertEqual(inserts, [(1, 4), (2, 4)])

    def test_future_stage_request_cannot_jump_from_three_to_seven(self):
        conn, cursor = self.connection()
        snapshot = ([trainee()], {1: {3: semester(3)}}, {})
        with (patch('models.evaluation_workspace.get_db_connection', return_value=conn),
              patch('models.evaluation_workspace._load_records', return_value=snapshot)):
            result = promote_batch_stage(2025, 6, batch_no='1')
        self.assertEqual(result['promoted'], 0)
        cursor.execute.assert_not_called()

    def test_legacy_status_column_is_ignored_on_upload(self):
        frame = pd.DataFrame([{'Ticket No': 'T-1', 'Course Year': 2, 'Semester': 3 - 2,
                               'Semester Status': 'completed', 'Training Marks': 80}])
        with (patch('services.excel.evaluation_import.pd.read_excel', return_value=frame),
              patch('services.excel.evaluation_import.get_student_ticket_id_map', return_value={'T-1': 1}),
              patch('services.excel.evaluation_import.bulk_upsert_evaluations', return_value=1) as save):
            import_evaluations(BytesIO())
        self.assertEqual(save.call_args.args[0][0]['semester_status'], 'ongoing')

    def test_promotion_failure_returns_to_same_stage_with_message(self):
        from exceptions import ValidationError
        client, user = self.client()
        with (patch('models.user_model.get_user_by_id', return_value=user),
              patch('routes.evaluations.promote_batch_stage', side_effect=ValidationError('Marks missing'))):
            response = client.post('/evaluations/upload-excel/promote', data={
                'batch': 2025, 'batch_no': 2, 'stage': 3, 'return_to': 'batch'})
        self.assertEqual(response.status_code, 303)
        self.assertIn('/evaluations/batches/2025/2?stage=3', response.location)
        with client.session_transaction() as session:
            self.assertIn(('error', 'Marks missing'), session['_flashes'])


class AnnualProgressionRulesTests(TestCase):
    def test_midyear_requires_only_bits_and_year_end_requires_annual(self):
        from models.evaluations.progression import missing_requirement
        bits_only={'bits_saved_at':NOW,'marks_saved_at':None,'annual_complete':False}
        for stage in (1,3,5):
            self.assertIsNone(missing_requirement(bits_only,stage))
        for stage in (2,4,6,7):
            self.assertIn('annual',missing_requirement(bits_only,stage))
            self.assertIsNone(missing_requirement({**bits_only,'annual_complete':True},stage))
        self.assertIn('BITS',missing_requirement({'annual_complete':True},1))

    def test_midyear_workspace_marks_bits_only_student_ready(self):
        record={'semester_status':'ongoing','bits_saved_at':NOW,'marks_saved_at':None,'annual_complete':False}
        detail=describe_student(trainee(),1,{1:record},None)
        self.assertTrue(detail['saved'])
        self.assertTrue(detail['eligible'])
        self.assertFalse(describe_student(trainee(),2,{2:record},None)['eligible'])


    def test_year_one_ojt_only_is_not_ready_until_training_is_supplied(self):
        from models.year_one_training import YEAR_ONE_FIELDS
        from models.evaluations.progression import year_one_complete
        record={'training_marks':None,'scores':{field:8 for field in YEAR_ONE_FIELDS}}
        self.assertFalse(year_one_complete(record))
        self.assertFalse(describe_student(trainee(),0,{},record)['eligible'])
        self.assertTrue(year_one_complete({**record,'training_marks':0}))
        self.assertFalse(year_one_complete({'training_marks':80,'scores':{}}))
