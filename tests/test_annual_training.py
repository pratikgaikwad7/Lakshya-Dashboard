import json
from unittest import TestCase
from unittest.mock import MagicMock, patch

from exceptions import ConflictError, ValidationError
from schemas.evaluations import OJT_FIELDS
from models.annual_training import course_year, resolve_annual_marks, sync_annual_marks


class AnnualTrainingTests(TestCase):
    def marks(self, training=80):
        return {'training_marks':training, **{field:8 for field in OJT_FIELDS}}

    def stored(self):
        return (80,json.dumps({field:8 for field in OJT_FIELDS}),2)

    def test_mapping_and_year_five(self):
        self.assertEqual([course_year(i) for i in range(1,8)],[2,2,3,3,4,4,5])
        for number in (0,8):
            with self.assertRaises(ValidationError): course_year(number)

    def test_bits_only_save_reuses_annual_marks_without_writing_them(self):
        cursor=MagicMock();cursor.fetchone.return_value=self.stored()
        result=resolve_annual_marks(cursor,1,2,{'bits_cgpa':9},submitted=False)
        self.assertEqual(result,self.marks())
        self.assertEqual(cursor.execute.call_count,1)

    def test_first_year_of_bits_creates_one_annual_record(self):
        cursor=MagicMock();cursor.fetchone.return_value=None
        resolve_annual_marks(cursor,1,1,self.marks())
        sql,params=cursor.execute.call_args.args
        self.assertIn('INSERT INTO student_annual_training',sql)
        self.assertEqual(params[:3],(1,2,80))

    def test_missing_annual_marks_cannot_be_silently_created_by_bits_only_upload(self):
        cursor=MagicMock();cursor.fetchone.return_value=None
        with self.assertRaises(ValidationError):resolve_annual_marks(cursor,1,3,{},submitted=False)
        self.assertEqual(cursor.execute.call_count,1)

    def test_same_annual_values_do_not_create_a_second_record(self):
        cursor=MagicMock();cursor.fetchone.return_value=self.stored()
        resolve_annual_marks(cursor,1,2,self.marks())
        self.assertEqual(cursor.execute.call_count,1)

    def test_conflicting_excel_annual_marks_are_rejected(self):
        cursor=MagicMock();cursor.fetchone.return_value=self.stored()
        with self.assertRaises(ValidationError):resolve_annual_marks(cursor,1,2,self.marks(90))
        self.assertEqual(cursor.execute.call_count,1)

    def test_explicit_correction_requires_current_revision(self):
        cursor=MagicMock();cursor.fetchone.return_value=self.stored()
        with self.assertRaises(ConflictError):resolve_annual_marks(cursor,1,2,self.marks(90),allow_update=True,revision=1)
        result=resolve_annual_marks(cursor,1,2,self.marks(90),allow_update=True,revision=2)
        self.assertEqual(result['training_marks'],90)
        self.assertIn('revision=revision+1',cursor.execute.call_args.args[0])

    def test_sync_covers_only_the_year_without_touching_bits_or_submission(self):
        cursor=MagicMock();sync_annual_marks(cursor,1,2)
        sql,params=cursor.execute.call_args.args
        self.assertEqual(params,(2,1,1,2))
        self.assertNotIn('bits_cgpa=',sql)
        self.assertNotIn('marks_saved_at=',sql)
        sync_annual_marks(cursor,1,7)
        self.assertEqual(cursor.execute.call_args.args[1],(5,1,7,7))

    def test_excel_bits_only_row_marks_annual_as_omitted(self):
        import pandas as pd
        from services.excel.evaluation_import import import_evaluations
        frame=pd.DataFrame([{'Ticket No':'T1','Course Year':2,'Semester':2,'BITS CGPA':8.2}])
        with (patch('services.excel.evaluation_import.pd.read_excel',return_value=frame),
              patch('services.excel.evaluation_import.get_student_ticket_id_map',return_value={'T1':1}),
              patch('services.excel.evaluation_import.bulk_upsert_evaluations',return_value=1) as save):
            import_evaluations(None)
        row=save.call_args.args[0][0]
        self.assertFalse(row['annual_submitted'])
        self.assertTrue(row['bits_submitted'])


    def test_ojt_only_annual_record_does_not_complete_semester(self):
        cursor=MagicMock()
        cursor.fetchone.return_value=(None,json.dumps({field:8 for field in OJT_FIELDS}),2)
        with self.assertRaises(ValidationError):
            resolve_annual_marks(cursor,1,1,{'bits_cgpa':7},submitted=False)
        self.assertEqual(cursor.execute.call_count,1)

    def test_missing_training_can_be_explicitly_completed_with_zero(self):
        cursor=MagicMock()
        cursor.fetchone.return_value=(None,json.dumps({field:8 for field in OJT_FIELDS}),2)
        result=resolve_annual_marks(cursor,1,1,self.marks(0),allow_update=True,revision=2)
        self.assertEqual(result['training_marks'],0)
        self.assertIn('UPDATE student_annual_training',cursor.execute.call_args.args[0])

    def test_bits_only_import_can_defer_annual_marks_without_creating_them(self):
        cursor=MagicMock();cursor.fetchone.return_value=None
        result=resolve_annual_marks(cursor,1,1,{},submitted=False,allow_incomplete=True)
        self.assertTrue(all(value is None for value in result.values()))
        self.assertEqual(cursor.execute.call_count,1)
