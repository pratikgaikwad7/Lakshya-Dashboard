"""One progression rule shared by batch and individual actions."""

ANNUAL_COMPLETE_SQL = '''EXISTS (
    SELECT 1 FROM student_annual_training a
    WHERE a.student_id=student_evaluations.student_id
      AND a.course_year=(student_evaluations.semester-1)/2+2
      AND a.training_marks IS NOT NULL
)'''


def missing_requirement(record, semester):
    bits_saved = record.get('bits_saved_at') or record.get('marks_saved_at')
    if not bits_saved:
        return 'Save semester BITS marks before promotion.'
    # Semesters 1/3/5 end midway through an academic year.
    if semester in (2, 4, 6, 7) and not record.get('annual_complete', bool(record.get('marks_saved_at'))):
        return 'Save annual Training and OJT marks at year end before promotion.'
    return None


def requirement_label(stage):
    if stage == 0:
        return 'Year 1 Training and OJT marks'
    if stage in (1, 3, 5):
        return 'semester BITS marks only; annual Training/OJT can be added at year end'
    return 'semester BITS and annual Training/OJT marks'


def year_one_complete(record):
    if not record:
        return False
    # Legacy callers provide only the submission marker; DB records include both.
    if 'training_marks' not in record:
        return True
    if record['training_marks'] is None:
        return False
    from models.db import decode_json
    from models.year_one_training import YEAR_ONE_FIELDS
    scores = decode_json(record.get('scores'), {})
    return all(field in scores and scores[field] is not None for field in YEAR_ONE_FIELDS)
