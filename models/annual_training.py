"""One canonical Training/OJT record per student and course year (Years 2–5).

Semester columns remain synchronized projections for existing reports/analytics.
BITS CGPA and submission status remain independent for every semester.
"""
import json
from exceptions import ConflictError, ValidationError
from models.db import decode_json, get_db_connection
from schemas.evaluations import OJT_FIELDS

ANNUAL_FIELDS = ('training_marks', *OJT_FIELDS)


def course_year(semester):
    if not isinstance(semester, int) or not 1 <= semester <= 7:
        raise ValidationError('Semester must be from 1 to 7.')
    return (semester - 1) // 2 + 2


def get_annual_training(student_id, semester):
    with get_db_connection() as conn, conn.cursor(dictionary=True) as cursor:
        cursor.execute('SELECT * FROM student_annual_training WHERE student_id=%s AND course_year=%s',
                       (student_id, course_year(semester)))
        row = cursor.fetchone()
    if row:
        row['scores'] = decode_json(row['scores'])
    return row


def resolve_annual_marks(cursor, student_id, semester, data, submitted=True, allow_update=False, revision=None, allow_incomplete=False):
    """Called with the student row locked; never commits independently."""
    year = course_year(semester)
    cursor.execute('SELECT training_marks,scores,revision FROM student_annual_training WHERE student_id=%s AND course_year=%s FOR UPDATE',
                   (student_id, year))
    row = cursor.fetchone()
    # Supports normal tuple cursors (imports) and dictionary cursors (editor).
    if row:
        training, stored, current_revision = ((row['training_marks'], row['scores'], row['revision'])
                                             if isinstance(row, dict) else row)
        scores = decode_json(stored)
        values = {'training_marks': float(training or 0), **{field: float(scores.get(field) or 0) for field in OJT_FIELDS}}
        if not submitted:
            if training is None and not allow_incomplete:
                raise ValidationError(f'Save Year {year} Training marks before completing semester BITS marks.')
            return {**values, 'training_marks': None} if training is None else values
        requested = {field: float(data.get(field) or 0) for field in ANNUAL_FIELDS}
        if requested == values and training is not None:
            return values
        if not allow_update:
            raise ValidationError(f'Year {year} Training/OJT marks are already saved. Leave annual marks blank in Excel, or edit the annual record in the evaluation sheet.')
        if str(revision) != str(current_revision):
            raise ConflictError('Annual marks changed. Reload the evaluation sheet before saving.')
        cursor.execute('UPDATE student_annual_training SET training_marks=%s,scores=%s,revision=revision+1,updated_at=CURRENT_TIMESTAMP WHERE student_id=%s AND course_year=%s',
                       (requested['training_marks'], json.dumps({field: requested[field] for field in OJT_FIELDS}), student_id, year))
        return requested
    if not submitted and allow_incomplete:
        return {field: None for field in ANNUAL_FIELDS}
    if not submitted:
        raise ValidationError(f'Save Year {year} Training/OJT marks once before saving semester BITS marks.')
    values = {field: float(data.get(field) or 0) for field in ANNUAL_FIELDS}
    cursor.execute('INSERT INTO student_annual_training (student_id,course_year,training_marks,scores) VALUES (%s,%s,%s,%s)',
                   (student_id, year, values['training_marks'], json.dumps({field: values[field] for field in OJT_FIELDS})))
    return values


def sync_annual_marks(cursor, student_id, semester):
    """Refresh both semester projections without touching BITS or saved/status flags."""
    year = course_year(semester)
    first = (year - 2) * 2 + 1
    assignments = ['training_marks=COALESCE(a.training_marks,e.training_marks)'] + [
        f"{field}=CAST(a.scores->>'{field}' AS NUMERIC(5,2))" for field in OJT_FIELDS]
    cursor.execute('UPDATE student_evaluations e SET ' + ','.join(assignments)
                   + ' FROM student_annual_training a WHERE a.student_id=e.student_id AND a.course_year=%s'
                   + ' AND e.student_id=%s AND e.semester BETWEEN %s AND %s',
                   (year, student_id, first, min(first + 1, 7)))
