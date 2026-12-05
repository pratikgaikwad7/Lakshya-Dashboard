"""Plant-scoped batch submission tracking and atomic stage progression."""
from collections import Counter, defaultdict

from exceptions import NotFoundError, ValidationError
from models.db import get_db_connection
from models.annual_training import sync_annual_marks
from models.evaluations.progression import ANNUAL_COMPLETE_SQL, missing_requirement, requirement_label, year_one_complete


def stage_info(stage):
    if not 0 <= stage <= 7:
        raise ValidationError('Select Year 1 training or a semester from 1 to 7.')
    year = 1 if stage == 0 else (stage - 1) // 2 + 2
    return {'stage': stage, 'year': year, 'semester': stage or None,
            'label': 'Year 1 · Training & OJT' if stage == 0 else f'Year {year} · Semester {stage}'}


def _load_records(cursor, plant=None, batch=None, lock=False):
    conditions = ["status = 'active'", 'batch_year IS NOT NULL']
    params = []
    if plant:
        conditions.append('plant_location = %s')
        params.append(plant)
    if batch is not None:
        conditions.append('batch_year = %s')
        params.append(batch)
    cursor.execute('SELECT id, ticket_no, employee_name, batch_year, batch_no, plant_location '
                   'FROM students WHERE ' + ' AND '.join(conditions) + ' ORDER BY id' + (' FOR UPDATE' if lock else ''), tuple(params))
    students = cursor.fetchall()
    if not students:
        return [], {}, {}
    ids = tuple(student['id'] for student in students)
    placeholders = ','.join(['%s'] * len(ids))
    cursor.execute(f'SELECT student_id, semester, semester_status, marks_saved_at, bits_saved_at, {ANNUAL_COMPLETE_SQL} AS annual_complete FROM student_evaluations WHERE student_id IN ({placeholders}) ORDER BY student_id, semester' + (' FOR UPDATE' if lock else ''), ids)
    semesters = defaultdict(dict)
    for row in cursor.fetchall():
        semesters[row['student_id']][row['semester']] = row
    cursor.execute(f'SELECT student_id, status, updated_at, training_marks, scores FROM student_year_one_training WHERE student_id IN ({placeholders}) ORDER BY student_id' + (' FOR UPDATE' if lock else ''), ids)
    year_one = {row['student_id']: row for row in cursor.fetchall()}
    return students, semesters, year_one


def student_stage(semesters):
    # A recorded later semester takes precedence over earlier training history.
    return max(semesters, default=0)


def describe_student(student, stage, semesters, year_one):
    current = student_stage(semesters)
    record = year_one if stage == 0 else semesters.get(stage)
    requirement = None if stage == 0 or not record else missing_requirement(record, stage)
    saved = year_one_complete(record) if stage == 0 else bool(record and requirement is None)
    status = record.get('status' if stage == 0 else 'semester_status') if record else 'not_started'
    if not saved:
        reason = requirement or 'Marks not saved'
    elif current > stage or any(number > stage for number in semesters):
        reason = 'Already in a later semester'
    elif current < stage:
        reason = 'Earlier stage still active'
    elif stage == 7 and status == 'completed':
        reason = 'Final semester completed'
    else:
        reason = None
    return {**student, 'current_stage': current, 'saved': saved, 'stage_status': status,
            'eligible': reason is None, 'reason': reason,
            'saved_at': (record.get('updated_at') if stage == 0 else (record.get('bits_saved_at') or record.get('marks_saved_at'))) if record else None}


def build_workspace(students, semesters, year_one, batch=None, stage=None, show='pending', page=1, batch_no=None):
    groups = {}
    for student in students:
        records = semesters.get(student['id'], {})
        current = student_stage(records)
        key = (student['batch_year'], student.get('batch_no'), current)
        group = groups.setdefault(key, {'batch_year': key[0], 'batch_no': key[1], **stage_info(current), 'total': 0, 'saved': 0, 'eligible': 0, 'completed': 0})
        detail = describe_student(student, current, records, year_one.get(student['id']))
        group['total'] += 1
        group['saved'] += int(detail['saved'])
        group['eligible'] += int(detail['eligible'])
        group['completed'] += int(detail['stage_status'] == 'completed')
    overview = sorted(groups.values(), key=lambda item: (-item['batch_year'], item['batch_no'] or 0, item['stage']))
    for group in overview:
        group['pending'] = group['total'] - group['saved']
        group['status'] = 'Completed' if group['completed'] == group['total'] else 'Ongoing'
    cohorts = {}
    for student in students:
        key = (student['batch_year'], student.get('batch_no'))
        cohort = cohorts.setdefault(key, {'batch_year': key[0], 'batch_no': key[1],
            'batch_key': str(key[1]) if key[1] is not None else 'unassigned', 'total': 0})
        cohort['total'] += 1
    cohort_list = sorted(cohorts.values(), key=lambda row: (-row['batch_year'], row['batch_no'] or 0))
    batches = sorted({student['batch_year'] for student in students}, reverse=True)
    if batch is not None and batch not in batches:
        raise NotFoundError('This active batch is not available to your account.')
    batch = batch if batch is not None else (batches[0] if batches else None)
    candidates = [row for row in cohort_list if row['batch_year'] == batch]
    if batch_no is not None:
        selected = next((row for row in candidates if row['batch_key'] == str(batch_no)), None)
        if not selected:
            raise NotFoundError('This batch number is not available to your account.')
    else:
        selected = candidates[0] if candidates else None
    selected_no = selected['batch_no'] if selected else None
    selected_key = selected['batch_key'] if selected else 'unassigned'
    selected_overview = [item for item in overview if item['batch_year'] == batch and item['batch_no'] == selected_no]
    if stage is None:
        ongoing = [item['stage'] for item in selected_overview if item['completed'] < item['total']]
        stage = max(ongoing or [item['stage'] for item in selected_overview] or [0])
    info = stage_info(stage)
    details = [describe_student(student, stage, semesters.get(student['id'], {}), year_one.get(student['id']))
               for student in students if student['batch_year'] == batch and student.get('batch_no') == selected_no
               and (stage == 0 or stage in semesters.get(student['id'], {}))]
    details.sort(key=lambda row: (row['employee_name'] or '', row['ticket_no']))
    counts = {'total': len(details), 'saved': sum(row['saved'] for row in details),
              'eligible': sum(row['eligible'] for row in details)}
    counts['pending'] = counts['total'] - counts['saved']
    show = show if show in ('all', 'pending', 'saved') else 'pending'
    visible = [row for row in details if show == 'all' or row['saved'] == (show == 'saved')]
    pages = max(1, (len(visible) + 49) // 50)
    page = min(max(1, page), pages)
    return {'overview': overview, 'cohorts': cohort_list, 'selected_batch_no': selected_no,
            'selected_batch_key': selected_key, 'selected_overview': selected_overview, 'batches': batches, 'selected_batch': batch, 'selected_stage': stage,
            'stage': info, 'required_marks': requirement_label(stage), 'next_stage': stage_info(stage + 1) if stage < 7 else None,
            'stages': [stage_info(number) for number in range(8)], 'counts': counts,
            'students': visible[(page - 1) * 50:page * 50], 'filtered_total': len(visible),
            'all_students': details, 'show': show, 'page': page, 'pages': pages}


def get_workspace(plant=None, batch=None, stage=None, show='pending', page=1, batch_no=None):
    with get_db_connection() as conn, conn.cursor(dictionary=True) as cursor:
        students, semesters, year_one = _load_records(cursor, plant)
    return build_workspace(students, semesters, year_one, batch, stage, show, page, batch_no)


def promote_batch_stage(batch, stage, plant=None, batch_no=None):
    stage_info(stage)
    with get_db_connection() as conn, conn.cursor(dictionary=True) as cursor:
        try:
            students, semesters, year_one = _load_records(cursor, plant, batch, lock=True)
            batch_numbers = {student.get('batch_no') for student in students}
            if batch_no is None and len(batch_numbers) > 1:
                raise ValidationError('Select a batch number before promotion.')
            if batch_no is not None:
                students = [student for student in students
                            if (str(student.get('batch_no')) if student.get('batch_no') is not None else 'unassigned') == str(batch_no)]
            if not students:
                raise NotFoundError('No active students in this batch are available to your account.')
            # Validate the whole current-stage group before any writes. No partial promotion.
            pending = [student for student in students
                       if student_stage(semesters.get(student['id'], {})) == stage
                       and not describe_student(student, stage, semesters.get(student['id'], {}),
                                                year_one.get(student['id']))['saved']]
            if pending:
                raise ValidationError(f'{len(pending)} students in this stage still have unsaved marks. Save the required marks before promoting the batch.')
            promoted = 0
            skipped = Counter()
            for student in students:
                detail = describe_student(student, stage, semesters.get(student['id'], {}), year_one.get(student['id']))
                if not detail['eligible']:
                    skipped[detail['reason']] += 1
                    continue
                if stage == 0:
                    cursor.execute("UPDATE student_year_one_training SET status = 'completed', revision = revision + 1, updated_at = CURRENT_TIMESTAMP WHERE student_id = %s", (student['id'],))
                else:
                    cursor.execute("UPDATE student_evaluations SET semester_status = 'completed', updated_at = CURRENT_TIMESTAMP WHERE student_id = %s AND semester = %s", (student['id'], stage))
                if stage < 7:
                    cursor.execute("INSERT INTO student_evaluations (student_id, semester, semester_status) VALUES (%s, %s, 'ongoing')", (student['id'], stage + 1))
                    sync_annual_marks(cursor,student['id'],stage+1)
                promoted += 1
            conn.commit()
            return {'promoted': promoted, 'skipped': dict(skipped)}
        except Exception:
            conn.rollback()
            raise
