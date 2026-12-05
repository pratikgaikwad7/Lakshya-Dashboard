"""Canonical annual Training/OJT; retain every original semester mark before merging."""
import json
from schemas.evaluations import OJT_FIELDS


def upgrade(cursor):
    cursor.execute('''CREATE TABLE IF NOT EXISTS student_annual_training (
        student_id INT NOT NULL,
        course_year INT NOT NULL,
        training_marks DECIMAL(10,2) NOT NULL DEFAULT 0,
        scores JSON NOT NULL,
        revision INT NOT NULL DEFAULT 1,
        marks_saved_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        source_semester INT NULL,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        PRIMARY KEY(student_id,course_year),
        FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE,
        CHECK(course_year BETWEEN 2 AND 5), CHECK(training_marks BETWEEN 0 AND 100)
    ) ENGINE=InnoDB''')
    cursor.execute('''CREATE TABLE IF NOT EXISTS annual_training_migration_backup (
        student_id INT NOT NULL, semester INT NOT NULL, original_record JSON NOT NULL,
        archived_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(student_id,semester)
    ) ENGINE=InnoDB''')
    cursor.execute('SELECT * FROM student_evaluations ORDER BY student_id,semester')
    columns = [column[0] for column in cursor.description]
    rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
    chosen = {}
    for row in rows:
        cursor.execute('INSERT IGNORE INTO annual_training_migration_backup (student_id,semester,original_record) VALUES (%s,%s,%s)',
                       (row['student_id'], row['semester'], json.dumps(row, default=str)))
        if row.get('marks_saved_at') is None:
            continue
        year = (row['semester'] - 1) // 2 + 2
        key = (row['student_id'], year)
        previous = chosen.get(key)
        if previous is None or (row['marks_saved_at'],row['semester']) > (previous['marks_saved_at'],previous['semester']):
            chosen[key] = row
    for (student_id, year), row in chosen.items():
        cursor.execute('INSERT IGNORE INTO student_annual_training (student_id,course_year,training_marks,scores,marks_saved_at,source_semester) VALUES (%s,%s,%s,%s,%s,%s)',
                       (student_id,year,row['training_marks'],json.dumps({field:float(row.get(field) or 0) for field in OJT_FIELDS}),row['marks_saved_at'],row['semester']))
    assignments = ['e.training_marks=a.training_marks'] + [
        f"e.{field}=CAST(JSON_UNQUOTE(JSON_EXTRACT(a.scores,'$.{field}')) AS DECIMAL(5,2))" for field in OJT_FIELDS]
    cursor.execute('UPDATE student_evaluations e JOIN student_annual_training a ON a.student_id=e.student_id AND a.course_year=FLOOR((e.semester-1)/2)+2 SET '
                   + ','.join(assignments) + ',e.updated_at=e.updated_at')
