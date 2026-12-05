"""Lightweight cohort summaries for evaluation navigation."""
from models.db import get_db_connection


def get_evaluation_batches(plant=None):
    with get_db_connection() as conn, conn.cursor(dictionary=True) as cursor:
        query = '''
            SELECT s.batch_year, s.batch_no, COUNT(*) AS student_count,
                   COUNT(*) FILTER (WHERE s.status = 'active') AS active_count,
                   COUNT(*) FILTER (WHERE s.status = 'dropped') AS dropped_count,
                   SUM(CASE WHEN s.status <> 'dropped' THEN 1 ELSE 0 END) AS programme_students,
                   SUM(CASE WHEN s.status <> 'dropped' AND
                       (s.status = 'completed' OR final_record.student_id IS NOT NULL)
                       THEN 1 ELSE 0 END) AS programme_completed
            FROM students s
            LEFT JOIN (
                SELECT DISTINCT student_id FROM student_evaluations
                WHERE semester = 7 AND semester_status = 'completed'
            ) final_record ON final_record.student_id = s.id
        '''
        params = ()
        if plant:
            query += ' WHERE s.plant_location = %s'
            params = (plant,)
        query += ' GROUP BY s.batch_year, s.batch_no ORDER BY s.batch_year DESC, s.batch_no ASC'
        cursor.execute(query, params)
        rows = cursor.fetchall()
    for row in rows:
        row['completed'] = bool(row['programme_students'] and row['programme_completed'] == row['programme_students'])
        year = row['batch_year']
        row['academic_year'] = f'{year}–{str(year + 1)[-2:]}' if year is not None else 'Year not recorded'
        row['batch_label'] = f"Batch {row['batch_no']}" if row['batch_no'] is not None else 'Batch number not recorded'
        row['year_key'] = str(year) if year is not None else 'unassigned'
        row['batch_key'] = str(row['batch_no']) if row['batch_no'] is not None else 'unassigned'
    return rows


def get_batch_stages(batch_year, batch_no, plant=None):
    """Aggregate stage availability without loading student histories."""
    from models.evaluations.filters import _build_filter_conditions
    scope = {'cohort_year': batch_year, 'cohort_batch': batch_no, 'plant_location': plant}
    conditions, params = _build_filter_conditions(scope)
    where = ' AND '.join(conditions)
    with get_db_connection() as conn, conn.cursor(dictionary=True) as cursor:
        cursor.execute(f'''
            SELECT e.semester AS stage, COUNT(*) AS recorded,
                   COUNT(*) FILTER (WHERE e.semester_status = 'completed') AS completed,
                   COUNT(*) FILTER (WHERE e.semester_status = 'ongoing') AS ongoing
            FROM student_evaluations e JOIN students s ON s.id = e.student_id
            WHERE {where} GROUP BY e.semester
            UNION ALL
            SELECT 0 AS stage, COUNT(*) AS recorded,
                   COALESCE(COUNT(*) FILTER (WHERE y.status = 'completed'), 0) AS completed,
                   COALESCE(COUNT(*) FILTER (WHERE y.status = 'ongoing'), 0) AS ongoing
            FROM student_year_one_training y JOIN students s ON s.id = y.student_id
            WHERE {where}
        ''', tuple(params + params))
        return {row['stage']: row for row in cursor.fetchall()}


def get_year_one_students(filters):
    from models.evaluations.filters import _build_filter_conditions
    conditions, params = _build_filter_conditions(filters)
    query = '''
        SELECT s.*, s.status AS student_status, NULL AS semester,
               e.semester_status, e.training_marks, e.scores AS year_one_scores,
               e.marks_saved_at
        FROM students s
        LEFT JOIN (
            SELECT student_id, status AS semester_status, training_marks, scores,
                   updated_at AS marks_saved_at, NULL AS bits_cgpa,
                   NULL AS calc_grand_total FROM student_year_one_training
        ) e ON e.student_id = s.id
    '''
    if conditions:
        query += ' WHERE ' + ' AND '.join(conditions)
    query += ' ORDER BY s.employee_name, s.id'
    with get_db_connection() as conn, conn.cursor(dictionary=True) as cursor:
        cursor.execute(query, tuple(params))
        return cursor.fetchall()
