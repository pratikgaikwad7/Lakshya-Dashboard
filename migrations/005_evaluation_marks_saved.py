"""Distinguish submitted marks (including zero) from initial blank semester rows."""


def upgrade(cursor):
    cursor.execute("SHOW COLUMNS FROM student_evaluations LIKE 'marks_saved_at'")
    if cursor.fetchone():
        return
    cursor.execute('ALTER TABLE student_evaluations ADD COLUMN marks_saved_at DATETIME NULL')
    cursor.execute('''
        UPDATE student_evaluations SET marks_saved_at = updated_at, updated_at = updated_at
        WHERE COALESCE(training_marks, 0) > 0 OR COALESCE(bits_cgpa, 0) > 0
           OR COALESCE(score_attendance, 0) > 0 OR COALESCE(score_suggestions, 0) > 0
           OR COALESCE(score_projects, 0) > 0 OR COALESCE(score_recognitions, 0) > 0
           OR COALESCE(score_safety, 0) > 0 OR COALESCE(score_discipline, 0) > 0
           OR COALESCE(score_bits_attendance, 0) > 0 OR COALESCE(score_equipment, 0) > 0
           OR COALESCE(score_shop_task, 0) > 0 OR COALESCE(score_function_output, 0) > 0
    ''')
