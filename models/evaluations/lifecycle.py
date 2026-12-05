import json
from datetime import datetime, timezone

from exceptions import ValidationError

from models.db import decode_json, get_db_connection
from models.annual_training import resolve_annual_marks, sync_annual_marks
from models.evaluations.progression import ANNUAL_COMPLETE_SQL, missing_requirement

def promote_student_semester(student_id):
    conn = get_db_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        
        cursor.execute("SELECT status FROM students WHERE id = %s FOR UPDATE", (student_id,))
        student = cursor.fetchone()
        
        if not student or student['status'] != 'active':
            conn.rollback()
            conn.close()
            return False, "Cannot promote non-active student."

        cursor.execute(f"SELECT id, semester, marks_saved_at, bits_saved_at, {ANNUAL_COMPLETE_SQL} AS annual_complete FROM student_evaluations WHERE student_id = %s AND semester_status = 'ongoing' ORDER BY semester DESC LIMIT 1 FOR UPDATE", (student_id,))
        current = cursor.fetchone()
        
        if not current:
            conn.rollback()
            conn.close()
            return False, "No active semester found."
        
        requirement = missing_requirement(current, current['semester'])
        if requirement:
            conn.rollback()
            conn.close()
            return False, requirement

        current_sem = current['semester']
        
        if current_sem >= 7:
            conn.rollback()
            conn.close()
            return False, "Maximum semester limit (7) reached. Use 'End 7th Semester'."

        next_sem = current_sem + 1
        
        cursor.execute("UPDATE student_evaluations SET semester_status = 'completed', updated_at = CURRENT_TIMESTAMP WHERE id = %s AND semester_status = 'ongoing'", (current['id'],))
        if cursor.rowcount != 1:
            conn.rollback()
            conn.close()
            return False, "Semester was already completed by another request."
        cursor.execute("INSERT INTO student_evaluations (student_id, semester, semester_status) VALUES (%s, %s, 'ongoing')", (student_id, next_sem))
        sync_annual_marks(cursor,student_id,next_sem)
        
        conn.commit()
        conn.close()
        return True, f"Promoted to Semester {next_sem}"
    except Exception:
        conn.rollback()
        conn.close()
        raise

def end_seventh_semester(student_id):
    conn = get_db_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        
        cursor.execute("SELECT status FROM students WHERE id = %s FOR UPDATE", (student_id,))
        student = cursor.fetchone()
        
        if not student or student['status'] != 'active':
            conn.rollback()
            conn.close()
            return False, "Student is not active."

        cursor.execute(f"SELECT id, semester, marks_saved_at, bits_saved_at, {ANNUAL_COMPLETE_SQL} AS annual_complete FROM student_evaluations WHERE student_id = %s AND semester_status = 'ongoing' ORDER BY semester DESC LIMIT 1 FOR UPDATE", (student_id,))
        current = cursor.fetchone()
        
        if not current:
            conn.rollback()
            conn.close()
            return False, "No active semester found."
            
        requirement = missing_requirement(current, current['semester'])
        if requirement:
            conn.rollback()
            conn.close()
            return False, requirement

        if current['semester'] != 7:
            conn.rollback()
            conn.close()
            return False, "Can only end Semester 7."

        cursor.execute("UPDATE student_evaluations SET semester_status = 'completed', updated_at = CURRENT_TIMESTAMP WHERE id = %s AND semester_status = 'ongoing'", (current['id'],))
        if cursor.rowcount != 1:
            conn.rollback()
            conn.close()
            return False, "Semester was already completed by another request."
        
        conn.commit()
        conn.close()
        return True, "Semester 7 Ended Successfully!"
    except Exception:
        conn.rollback()
        conn.close()
        raise

def upsert_evaluation_scores(student_id, semester, data):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    query = "UPDATE student_evaluations SET bits_cgpa=%s,bits_saved_at=CURRENT_TIMESTAMP,marks_saved_at=CURRENT_TIMESTAMP,updated_at=CURRENT_TIMESTAMP WHERE student_id=%s AND semester=%s"
    values = (data.get('bits_cgpa', 0), student_id, semester)
    try:
        cursor.execute("SELECT status FROM students WHERE id = %s FOR UPDATE", (student_id,))
        student = cursor.fetchone()
        if not student or student['status'] != 'active':
            conn.rollback()
            return False, "Evaluation locked: Student is not active."
        if semester < 1 or semester > 7:
            conn.rollback()
            return False, "Invalid semester."

        cursor.execute("SELECT semester_status FROM student_evaluations WHERE student_id=%s AND semester=%s FOR UPDATE", (student_id,semester))
        evaluation = cursor.fetchone()
        if not evaluation or evaluation['semester_status'] != 'ongoing':
            conn.rollback()
            return False, "Evaluation locked: Semester is not ongoing."
        if data.get('annual_submitted', True):
            resolve_annual_marks(cursor,student_id,semester,data, submitted=True,
                                 allow_update=data.get('annual_update', False), revision=data.get('annual_revision'))
        cursor.execute(query, values)
        sync_annual_marks(cursor,student_id,semester)
        conn.commit()
        return True, "Scores updated successfully."
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def bulk_upsert_evaluations(records):
    if not records:
        return 0

    conn = get_db_connection()
    cursor = conn.cursor()
    
    query = """
        INSERT INTO student_evaluations 
        (student_id, semester, semester_status, score_attendance, score_suggestions, 
         score_projects, score_recognitions, score_safety, score_discipline, 
         score_bits_attendance, score_equipment, score_shop_task, score_function_output, 
         training_marks, bits_cgpa, marks_saved_at, bits_saved_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (student_id, semester) DO UPDATE SET
        score_attendance = COALESCE(EXCLUDED.score_attendance, student_evaluations.score_attendance),
        score_suggestions = COALESCE(EXCLUDED.score_suggestions, student_evaluations.score_suggestions),
        score_projects = COALESCE(EXCLUDED.score_projects, student_evaluations.score_projects),
        score_recognitions = COALESCE(EXCLUDED.score_recognitions, student_evaluations.score_recognitions),
        score_safety = COALESCE(EXCLUDED.score_safety, student_evaluations.score_safety),
        score_discipline = COALESCE(EXCLUDED.score_discipline, student_evaluations.score_discipline),
        score_bits_attendance = COALESCE(EXCLUDED.score_bits_attendance, student_evaluations.score_bits_attendance),
        score_equipment = COALESCE(EXCLUDED.score_equipment, student_evaluations.score_equipment),
        score_shop_task = COALESCE(EXCLUDED.score_shop_task, student_evaluations.score_shop_task),
        score_function_output = COALESCE(EXCLUDED.score_function_output, student_evaluations.score_function_output),
        training_marks = COALESCE(EXCLUDED.training_marks, student_evaluations.training_marks),
        bits_cgpa = COALESCE(EXCLUDED.bits_cgpa, student_evaluations.bits_cgpa),
        marks_saved_at = COALESCE(EXCLUDED.marks_saved_at, student_evaluations.marks_saved_at),
        bits_saved_at = COALESCE(EXCLUDED.bits_saved_at, student_evaluations.bits_saved_at),
        updated_at = CURRENT_TIMESTAMP
    """
    
    values = []
    semester_records = [rec for rec in records if rec.get('record_type') != 'year_one']
    for rec in semester_records:
        values.append(
            (
                rec.get('student_id'),
                rec.get('semester'),
                'ongoing',
                rec.get('score_attendance', 0),
                rec.get('score_suggestions', 0),
                rec.get('score_projects', 0),
                rec.get('score_recognitions', 0),
                rec.get('score_safety', 0),
                rec.get('score_discipline', 0),
                rec.get('score_bits_attendance', 0),
                rec.get('score_equipment', 0),
                rec.get('score_shop_task', 0),
                rec.get('score_function_output', 0),
                rec.get('training_marks', 0),
                rec.get('bits_cgpa', 0)
            )
        )
    
    try:
        for index, rec in enumerate(semester_records):
            cursor.execute('SELECT id FROM students WHERE id=%s FOR UPDATE', (rec['student_id'],))
            cursor.fetchone()
            annual = resolve_annual_marks(cursor, rec['student_id'], int(rec['semester']), rec,
                                          submitted=rec.get('annual_submitted', True), allow_incomplete=True)
            values[index] = (rec['student_id'],rec['semester'],'ongoing',
                             *(annual[field] for field in ('score_attendance','score_suggestions','score_projects','score_recognitions','score_safety','score_discipline','score_bits_attendance','score_equipment','score_shop_task','score_function_output')),
                             annual['training_marks'],rec.get('bits_cgpa',0) if rec.get('bits_submitted',True) else None,
                             datetime.now(timezone.utc) if rec.get('bits_submitted',True) else None,
                             datetime.now(timezone.utc) if rec.get('bits_submitted',True) else None)
        if values:
            cursor.executemany(query, values)
        for rec in semester_records:
            sync_annual_marks(cursor,rec['student_id'],int(rec['semester']))
        success_count = len(records)
        
        # Scores and report fields commit together, or roll back together.
        for rec in semester_records:
            placement = rec.get('placement')
            if not placement:
                continue
            # Serialize against the profile editor and other imports.
            cursor.execute('SELECT id FROM students WHERE id = %s FOR UPDATE', (rec['student_id'],))
            cursor.fetchone()
            cursor.execute(
                'SELECT start_date, end_date FROM student_placements WHERE student_id = %s AND current_semester = %s',
                (rec['student_id'], rec['semester']),
            )
            existing = cursor.fetchone()
            start = placement.get('start_date', existing[0] if existing else None)
            end = placement.get('end_date', existing[1] if existing else None)
            if end and (not start or end < start):
                raise ValidationError('Rotation dates conflict with the saved record. Upload both dates together.')
            fields = [field for field in (
                'plant_location', 'department', 'function', 'reporting_manager', 'bc_no',
                'start_date', 'end_date', 'skills', 'achievements',
            ) if field in placement]
            insert_fields = list(dict.fromkeys([*fields, 'skills', 'achievements']))
            data = [json.dumps(placement.get(field, [])) if field in ('skills', 'achievements')
                    else placement[field] for field in insert_fields]
            columns = ', '.join(f'"{field}"' for field in insert_fields)
            placeholders = ', '.join(['%s'] * (len(insert_fields) + 2))
            updates = ', '.join(f'"{field}" = EXCLUDED."{field}"' for field in fields)
            cursor.execute(
                f'INSERT INTO student_placements (student_id, semester, {columns}) '
                f'VALUES ({placeholders}) ON CONFLICT (student_id, current_semester) DO UPDATE SET {updates}, revision = student_placements.revision + 1',
                (rec['student_id'], rec['semester'], *data),
            )

        for rec in records:
            if rec.get('record_type') != 'year_one':
                continue
            cursor.execute('SELECT year_one_rotation FROM students WHERE id = %s FOR UPDATE', (rec['student_id'],))
            registered = cursor.fetchone()
            initial_rotation = decode_json(registered[0]) if registered else {}
            if not isinstance(initial_rotation, dict):
                initial_rotation = {}
            cursor.execute('SELECT rotation FROM student_year_one_training WHERE student_id = %s', (rec['student_id'],))
            existing = cursor.fetchone()
            rotation = decode_json(existing[0]) if existing else {
                'plant_location': None, 'department': None, 'function': None,
                'reporting_manager': None, 'bc_no': None, 'start_date': None,
                'end_date': None, 'skills': [], 'achievements': [],
            }
            if not existing:
                rotation.update(initial_rotation)
            for field, value in rec.get('placement', {}).items():
                rotation[field] = value.isoformat() if hasattr(value, 'isoformat') else value
            if rotation.get('end_date') and (not rotation.get('start_date') or rotation['end_date'] < rotation['start_date']):
                raise ValidationError('Year 1 rotation dates conflict with the saved record. Upload both dates together.')
            from models.year_one_training import YEAR_ONE_FIELDS
            scores = {field: rec.get(field, 0) for field in YEAR_ONE_FIELDS}
            cursor.execute("""
                INSERT INTO student_year_one_training (student_id, training_marks, scores, rotation, status)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (student_id) DO UPDATE SET training_marks = COALESCE(EXCLUDED.training_marks, student_year_one_training.training_marks), scores = EXCLUDED.scores,
                    rotation = EXCLUDED.rotation, revision = student_year_one_training.revision + 1, updated_at = CURRENT_TIMESTAMP
            """, (rec['student_id'], rec.get('training_marks', 0), json.dumps(scores),
                  json.dumps(rotation), 'ongoing'))

        conn.commit()
        conn.close()
        return success_count
    except Exception:
        conn.rollback()
        conn.close()
        raise
