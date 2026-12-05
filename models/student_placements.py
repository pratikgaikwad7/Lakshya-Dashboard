import json

from exceptions import ConflictError, NotFoundError
from models.db import decode_json, get_db_connection
from schemas.placements import PLACEMENT_FIELDS
from security.access import authorize_student_plant


def get_placements(student_id):
    with get_db_connection() as connection, connection.cursor(dictionary=True) as cursor:
        cursor.execute("""
            SELECT * FROM student_placements
            WHERE student_id = %s AND superseded = FALSE
        """, (student_id,))
        semesters = {}
        for row in cursor:
            for field in ('skills', 'achievements'):
                row[field] = decode_json(row[field])
            row['days'] = (row['end_date'] - row['start_date']).days + 1 if row['end_date'] else None
            semesters[row['semester']] = row
        return semesters


def placement_profiles(student, saved):
    """Resolve defaults without writing or replacing any saved semester."""
    carry = {field: student.get(field) for field, _, _ in PLACEMENT_FIELDS}
    profiles = {}
    for semester in range(1, 8):
        if semester in saved:
            profiles[semester] = saved[semester]
            carry = {field: saved[semester].get(field) for field in carry}
        else:
            profiles[semester] = {
                **carry, 'start_date': None, 'end_date': None, 'days': None,
                'skills': [], 'achievements': [],
            }
    return profiles


def get_placement_options(plant=None):
    with get_db_connection() as connection, connection.cursor(dictionary=True) as cursor:
        query = """
            SELECT DISTINCT plant_location, department, function, reporting_manager
            FROM students
        """
        if plant:
            cursor.execute(query + ' WHERE plant_location = %s', (plant,))
        else:
            cursor.execute(query)
        rows = cursor.fetchall()
    return {
        field: sorted({row[field] for row in rows if row[field]})
        for field in ('plant_location', 'department', 'function', 'reporting_manager')
    }


def save_placement(student_id, semester, values, placement_id=None, revision=None):
    with get_db_connection() as connection, connection.cursor(dictionary=True) as cursor:
        # Serialize placement writes for this student, including concurrent inserts.
        cursor.execute('SELECT plant_location FROM students WHERE id = %s FOR UPDATE', (student_id,))
        student = cursor.fetchone()
        if not student:
            raise NotFoundError('Student not found.')
        authorize_student_plant(student)

        cursor.execute("""
            SELECT id FROM student_evaluations WHERE student_id = %s AND semester = %s
        """, (student_id, semester))
        if not cursor.fetchone():
            raise NotFoundError('Semester record not found.')

        cursor.execute("""
            SELECT id, revision FROM student_placements
            WHERE student_id = %s AND current_semester = %s
        """, (student_id, semester))
        current = cursor.fetchone()
        if placement_id is None and current:
            raise ConflictError('A placement already exists for this semester. Reload the profile to edit it.')
        if placement_id is not None:
            if not current or current['id'] != placement_id:
                raise NotFoundError('Placement record not found.')
            if current['revision'] != revision:
                raise ConflictError('This placement changed since you opened it. Reload the profile and try again.')

        fields = ('plant_location', 'department', 'function', 'reporting_manager',
                  'bc_no', 'start_date', 'end_date', 'skills', 'achievements')
        data = tuple(values[field] for field in fields[:-2]) + (
            json.dumps(values['skills']), json.dumps(values['achievements']),
        )
        if placement_id is None:
            cursor.execute("""
                INSERT INTO student_placements
                    (student_id, semester, plant_location, department, function,
                     reporting_manager, bc_no, start_date, end_date, skills, achievements)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (student_id, semester, *data))
        else:
            cursor.execute("""
                UPDATE student_placements
                SET plant_location = %s, department = %s, function = %s,
                    reporting_manager = %s, bc_no = %s, start_date = %s, end_date = %s,
                    skills = %s, achievements = %s, revision = revision + 1
                WHERE student_id = %s AND semester = %s AND id = %s
            """, (*data, student_id, semester, placement_id))
        connection.commit()
