import json
from datetime import date
from math import isfinite

from exceptions import ConflictError, ValidationError
from models.db import decode_json, get_db_connection
from schemas.evaluations import OJT_FIELDS
from schemas.placements import validate_placement
from security.access import authorize_student_plant

YEAR_ONE_FIELDS = tuple(field for field in OJT_FIELDS if field != 'score_bits_attendance')


def get_year_one_training(student_id):
    with get_db_connection() as connection, connection.cursor(dictionary=True) as cursor:
        cursor.execute('SELECT * FROM student_year_one_training WHERE student_id = %s', (student_id,))
        row = cursor.fetchone()
    if not row:
        return None
    row['scores'] = decode_json(row['scores'])
    row['rotation'] = decode_json(row['rotation'])
    for field in ('start_date', 'end_date'):
        value = row['rotation'].get(field)
        row['rotation'][field] = date.fromisoformat(value) if value else None
    rotation = row['rotation']
    rotation['days'] = (rotation['end_date'] - rotation['start_date']).days + 1 if rotation['end_date'] else None
    row['ojt_marks'] = sum(float(row['scores'].get(field, 0)) for field in YEAR_ONE_FIELDS)
    return row


def validate_year_one_training(form):
    scores = {}
    for field in (*YEAR_ONE_FIELDS, 'training_marks'):
        try:
            value = float(form.get(field, 0) or 0)
        except (TypeError, ValueError) as error:
            raise ValidationError(f'{field} must be a number.') from error
        maximum = 100 if field == 'training_marks' else 10
        if not isfinite(value) or not 0 <= value <= maximum:
            raise ValidationError(f'{field} must be between 0 and {maximum}.')
        scores[field] = value
    status = 'ongoing'  # Completion is controlled only by the promotion action.
    if status not in ('ongoing', 'completed'):
        raise ValidationError('Year 1 status must be ongoing or completed.')
    return scores.pop('training_marks'), scores, validate_placement(form), status


def save_year_one_training(student_id, form):
    training, scores, rotation, status = validate_year_one_training(form)
    for field in ('start_date', 'end_date'):
        rotation[field] = rotation[field].isoformat() if rotation[field] else None
    with get_db_connection() as connection, connection.cursor(dictionary=True) as cursor:
        try:
            cursor.execute('SELECT plant_location, status FROM students WHERE id = %s FOR UPDATE', (student_id,))
            student = cursor.fetchone()
            authorize_student_plant(student)
            if not student or student['status'] != 'active':
                raise ValidationError('Year 1 training can only be edited for an active trainee.')
            cursor.execute('SELECT revision FROM student_year_one_training WHERE student_id = %s', (student_id,))
            current = cursor.fetchone()
            expected = str(current['revision']) if current else '0'
            if str(form.get('revision', '0')) != expected:
                raise ConflictError('Year 1 changed since you opened it. Reload the page and try again.')
            cursor.execute('''
                INSERT INTO student_year_one_training (student_id, training_marks, scores, rotation, status)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (student_id) DO UPDATE SET training_marks = EXCLUDED.training_marks, scores = EXCLUDED.scores,
                    rotation = EXCLUDED.rotation, revision = student_year_one_training.revision + 1, updated_at = CURRENT_TIMESTAMP
            ''', (student_id, training, json.dumps(scores), json.dumps(rotation), status))
            connection.commit()
        except Exception:
            connection.rollback()
            raise
