from models.evaluations.progression import requirement_label
from pathlib import Path

from flask import Blueprint, flash, jsonify, render_template, request, redirect, send_file, url_for
from flask_login import current_user, login_required

from exceptions import AppError, NotFoundError, ValidationError
from extensions import limiter
from models.db import decode_json
from models.evaluation_model import (
    calculate_final_evaluation,
    create_initial_evaluation,
    end_seventh_semester,
    get_distinct_semesters,
    get_filtered_students_for_eval,
    get_gender_options,
    get_student_active_evaluation,
    get_student_all_evaluations_list,
    get_student_evaluation_by_sem,
    get_student_evaluation_history,
    get_student_last_evaluation,
    promote_student_semester,
    upsert_evaluation_scores,
)
from models.student_placements import get_placement_options, get_placements, placement_profiles, save_placement
from schemas.placements import PLACEMENT_FIELDS, validate_placement
from models.year_one_training import YEAR_ONE_FIELDS, get_year_one_training, save_year_one_training
from models.annual_training import get_annual_training, course_year
from models.evaluation_workspace import get_workspace, promote_batch_stage, stage_info
from models.evaluation_batches import get_evaluation_batches, get_batch_stages, get_year_one_students
from models.student_model import get_filter_options, get_student_by_id
from schemas.evaluations import validate_evaluation_scores, validate_semester
from security.access import (
    EVALUATION_MANAGEMENT_ROLES,
    assigned_plant_required,
    authorize_student_plant,
    roles_required,
)
from services.excel.common import WorkbookValidationError
from services.excel.evaluation_import import import_evaluations


evaluations_bp = Blueprint('evaluations', __name__)


OJT_SCORE_FIELDS = (
    ('Attendance', 'score_attendance', 'fa-calendar-check'),
    ('Suggestions', 'score_suggestions', 'fa-lightbulb'),
    ('Projects', 'score_projects', 'fa-diagram-project'),
    ('Recognitions', 'score_recognitions', 'fa-award'),
    ('Safety', 'score_safety', 'fa-shield-halved'),
    ('Discipline', 'score_discipline', 'fa-user-check'),
    ('BITS Attendance', 'score_bits_attendance', 'fa-book-open-reader'),
    ('Equipment', 'score_equipment', 'fa-screwdriver-wrench'),
    ('Shop Tasks', 'score_shop_task', 'fa-list-check'),
    ('Function Output', 'score_function_output', 'fa-chart-line'),
)


@evaluations_bp.route('/evaluations')
@roles_required(*EVALUATION_MANAGEMENT_ROLES)
def list_evaluations():
    restriction = assigned_plant_required() if current_user.role == 'SDC Coordinator' else None
    batches = get_evaluation_batches(restriction)
    # Keep saved links with a complete cohort selection useful.
    year = request.args.get('year')
    number = request.args.get('batch_no')
    if year and number:
        return redirect(url_for('evaluations.batch_evaluations', batch_year=year, batch_no=number,
                                **{key: value for key, value in request.args.items() if key not in ('year', 'batch_no', 'batch_year')}))
    if year:
        batches = [item for item in batches if item['year_key'] == year]
    if number:
        batches = [item for item in batches if item['batch_key'] == number]
    active_tab = 'completed' if request.args.get('tab') == 'completed' else 'ongoing'
    return render_template('evaluation_batches.html', active_tab=active_tab,
                           batch_tab_filters={key: value for key, value in request.args.items() if key != 'tab'},
                           ongoing_batches=[batch for batch in batches if not batch['completed']],
                           completed_batches=[batch for batch in batches if batch['completed']],
                           batch_link_filters={key: value for key, value in request.args.items() if key not in ('year', 'batch_no', 'batch_year')})


@evaluations_bp.get('/evaluations/batches/<batch_year>/<batch_no>')
@roles_required(*EVALUATION_MANAGEMENT_ROLES)
def batch_evaluations(batch_year, batch_no):
    restriction = assigned_plant_required() if current_user.role == 'SDC Coordinator' else None
    batches = get_evaluation_batches(restriction)
    batch = next((item for item in batches if item['year_key'] == batch_year and item['batch_key'] == batch_no), None)
    if not batch:
        raise NotFoundError('This batch is not available to your account.')
    stages = get_batch_stages(batch['batch_year'], batch['batch_no'], restriction)
    raw_stage = request.args.get('stage', request.args.get('semester'))
    if raw_stage in (None, ''):
        ongoing = [number for number, record in stages.items() if record['ongoing']]
        selected_stage = max(ongoing or [number for number, record in stages.items() if record['recorded']] or [0])
    else:
        try:
            selected_stage = int(raw_stage)
            stage_info(selected_stage)
        except ValueError as error:
            raise ValidationError('Select Year 1 training or Semester 1–7.') from error
    selected_year = stage_info(selected_stage)['year']
    semester_status = request.args.get('semester_status')
    if semester_status is None:
        semester_status = request.args.get('status', '')

    filters = {
        'semester': str(selected_stage) if selected_stage else '',
        'selected_stage': selected_stage,
        'semester_status': semester_status,
        'student_status': request.args.get('student_status', ''),
        'year': str(batch['batch_year']) if batch['batch_year'] is not None else '',
        'batch_no': str(batch['batch_no']) if batch['batch_no'] is not None else '',
        'cohort_year': batch['batch_year'],
        'cohort_batch': batch['batch_no'],
        'branch': request.args.get('branch', ''),
        'department': request.args.get('department', ''),
        'gender': request.args.get('gender', ''),
        'employee_name': request.args.get('employee_name', '').strip(),
        'ticket_no': request.args.get('ticket_no', ''),
        'function': request.args.get('function', ''),
        'bits_stream': request.args.get('bits_stream', ''),
        'plant_location': request.args.get('location', ''),
    }

    restriction = None
    if current_user.role == 'SDC Coordinator':
        restriction = assigned_plant_required()
        filters['plant_location'] = restriction

    students = get_year_one_students(filters) if selected_stage == 0 else get_filtered_students_for_eval(filters)
    for student in students:
        if selected_stage == 0:
            scores = decode_json(student.get('year_one_scores'), {})
            student['final_eval'] = {
                'training_total': float(student.get('training_marks') or 0),
                'ojt_total': sum(float(scores.get(field, 0)) for field in YEAR_ONE_FIELDS),
                'training_marks': float(student.get('training_marks') or 0),
                'ojt_marks': sum(float(scores.get(field, 0)) for field in YEAR_ONE_FIELDS) * 100 / 90,
            }
        else:
            student['final_eval'] = calculate_final_evaluation(student)

    return render_template(
        'student_evaluation.html',
        students=students,
        batch=batch,
        batch_options=batches,
        selected_stage=selected_stage,
        selected_course_year=selected_year,
        stage_details=stage_info(selected_stage),
        stage_required_marks=requirement_label(selected_stage),
        stage_records=stages,
        stage_link_filters={key: value for key, value in request.args.items() if key not in ('stage', 'semester', 'course_year', 'year', 'batch_no', 'batch_year')},
        list_url=url_for('evaluations.batch_evaluations', batch_year=batch_year, batch_no=batch_no),
        reset_url=url_for('evaluations.batch_evaluations', batch_year=batch_year, batch_no=batch_no, stage=selected_stage),
        filters=filters,
        filter_options=get_filter_options(plant_location_restriction=restriction),
        sem_numbers=get_distinct_semesters(),
        genders=get_gender_options(),
    )


@evaluations_bp.get('/evaluations/<int:student_id>/year-one')
@roles_required(*EVALUATION_MANAGEMENT_ROLES)
def year_one_evaluation(student_id):
    student = _authorize_student(student_id)
    year_one = get_year_one_training(student_id)
    return render_template('trainee_sheet.html', student=student, current_semester=0,
        batch_evaluation_url=_student_batch_evaluation_url(student, 0),
        year_one=year_one,
        year_one_metrics=[(field, label, icon) for label, field, icon in OJT_SCORE_FIELDS if field != 'score_bits_attendance'],
        status=year_one['status'] if year_one else 'ongoing',
        all_semesters=get_student_all_evaluations_list(student_id),
        is_latest_semester=False, active_semester=0, student_status=student.get('status', 'active'),
        can_manage_evaluations=True, placement_fields=PLACEMENT_FIELDS, placement_options={})


@evaluations_bp.route('/evaluations/<int:student_id>', methods=['GET', 'POST'])
@roles_required(*EVALUATION_MANAGEMENT_ROLES)
def evaluation_sheet(student_id):
    profile_student = _authorize_student(student_id)

    if request.method == 'POST':
        semester = validate_semester(request.form.get('semester', 1))
        scores = validate_evaluation_scores(request.form)
        scores['annual_submitted'] = 'training_marks' in request.form
        scores['annual_update'] = request.form.get('annual_update') == '1'
        scores['annual_revision'] = request.form.get('annual_revision')
        success, message = upsert_evaluation_scores(student_id, semester, scores)
        if not success:
            raise ValidationError(message)
        return redirect(url_for('evaluations.evaluation_sheet', student_id=student_id, semester=semester))

    active_evaluation = get_student_active_evaluation(student_id)
    if not active_evaluation:
        active_evaluation = get_student_last_evaluation(student_id)
        if not active_evaluation:
            return redirect(url_for('evaluations.year_one_evaluation', student_id=student_id))
    if not active_evaluation:
        raise NotFoundError('Could not initialize the evaluation record.')

    active_semester = active_evaluation['semester']
    viewing_semester = validate_semester(request.args.get('semester', active_semester))
    student = get_student_evaluation_by_sem(student_id, viewing_semester)
    if not student:
        viewing_semester = active_semester
        student = get_student_evaluation_by_sem(student_id, viewing_semester)
    if not student:
        raise NotFoundError('Evaluation record not found.')

    authorize_student_plant(student)
    return render_template(
        'trainee_sheet.html',
        student=student,
        current_semester=viewing_semester,
        annual_training=get_annual_training(student_id, viewing_semester),
        annual_course_year=course_year(viewing_semester),
        batch_evaluation_url=_student_batch_evaluation_url(student, viewing_semester),
        year_one=get_year_one_training(student_id),
        year_one_metrics=[(field, label, icon) for label, field, icon in OJT_SCORE_FIELDS if field != "score_bits_attendance"],
        final_eval=calculate_final_evaluation(student),
        status=student['semester_status'],
        all_semesters=get_student_all_evaluations_list(student_id),
        is_latest_semester=viewing_semester >= active_semester,
        active_semester=active_semester,
        student_status=student.get('status', 'active'),
        can_manage_evaluations=True,
        placements=placement_profiles(profile_student, get_placements(student_id)),
        placement_fields=PLACEMENT_FIELDS,
        placement_options=get_placement_options(
            assigned_plant_required() if current_user.role == 'SDC Coordinator' else None
        ),
    )


@evaluations_bp.route('/evaluations/<int:student_id>/profile')
@login_required
def student_progress_profile(student_id):
    student = _authorize_student(student_id)
    evaluations = get_student_evaluation_history(student_id)

    for evaluation in evaluations:
        evaluation['final_eval'] = calculate_final_evaluation(evaluation)
        evaluation['ojt_metrics'] = [
            {
                'label': label,
                'value': float(evaluation.get(field) or 0),
                'icon': icon,
            }
            for label, field, icon in OJT_SCORE_FIELDS
        ]

    completed_semesters = sum(
        evaluation.get('semester_status') == 'completed'
        for evaluation in evaluations
    )
    active_evaluation = next(
        (
            evaluation
            for evaluation in reversed(evaluations)
            if evaluation.get('semester_status') == 'ongoing'
        ),
        evaluations[-1] if evaluations else None,
    )
    summary = {
        'completed_semesters': completed_semesters,
        'current_semester': active_evaluation.get('semester') if active_evaluation else 0,
    }

    can_edit = current_user.role in EVALUATION_MANAGEMENT_ROLES
    plant = assigned_plant_required() if current_user.role == 'SDC Coordinator' else None
    year_one = get_year_one_training(student_id)
    return render_template(
        'student_progress_profile.html',
        student=student,
        evaluations=evaluations,
        summary=summary,
        year_one=year_one,
        year_one_metrics=[(field, label, icon) for label, field, icon in OJT_SCORE_FIELDS if field != "score_bits_attendance"],
        can_manage_evaluations=can_edit,
        placements=placement_profiles(student, get_placements(student_id)) if evaluations else {},
        placement_fields=PLACEMENT_FIELDS,
        placement_options=get_placement_options(plant) if can_edit and evaluations else {},
    )


@evaluations_bp.post('/evaluations/<int:student_id>/year-one')
@roles_required(*EVALUATION_MANAGEMENT_ROLES)
def save_year_one(student_id):
    _authorize_student(student_id)
    save_year_one_training(student_id, request.form)
    if request.form.get('return_view') == 'evaluation':
        return redirect(url_for('evaluations.year_one_evaluation', student_id=student_id, _anchor='year-1'), code=303)
    return redirect(url_for('evaluations.student_progress_profile', student_id=student_id, _anchor='year-1'), code=303)


@evaluations_bp.post('/evaluations/<int:student_id>/profile/placement/<int:semester>')
@evaluations_bp.post('/evaluations/<int:student_id>/profile/placement/<int:semester>/<int:placement_id>')
@roles_required(*EVALUATION_MANAGEMENT_ROLES)
def save_semester_placement(student_id, semester, placement_id=None):
    wants_json = request.accept_mimetypes.best == 'application/json'
    try:
        _authorize_student(student_id)
        semester = validate_semester(semester)
        revision = request.form.get('revision', type=int)
        save_placement(student_id, semester, validate_placement(request.form), placement_id, revision)
    except AppError as error:
        if wants_json:
            return jsonify(error=error.message), error.status_code
        raise
    return redirect(url_for(
        'evaluations.student_progress_profile', student_id=student_id, _anchor=f'semester-{semester}'
    ), code=303)


@evaluations_bp.route('/evaluations/<int:student_id>/promote', methods=['POST'])
@roles_required(*EVALUATION_MANAGEMENT_ROLES)
def move_next_semester(student_id):
    _authorize_student(student_id)
    success, message = promote_student_semester(student_id)
    if not success:
        raise ValidationError(message)
    return redirect(url_for('evaluations.evaluation_sheet', student_id=student_id))


@evaluations_bp.route('/evaluations/<int:student_id>/end-semester-seven', methods=['POST'])
@roles_required(*EVALUATION_MANAGEMENT_ROLES)
def end_semester_seven_route(student_id):
    _authorize_student(student_id)
    success, message = end_seventh_semester(student_id)
    if not success:
        raise ValidationError(message)
    return redirect(url_for('evaluations.evaluation_sheet', student_id=student_id))


@evaluations_bp.route('/evaluations/upload-excel', methods=['GET', 'POST'])
@roles_required(*EVALUATION_MANAGEMENT_ROLES)
@limiter.limit("10 per hour", methods=["POST"])
def upload_evaluations_excel():
    if request.method == 'GET':
        return _render_upload_workspace()

    if 'excel_file' not in request.files or request.files['excel_file'].filename == '':
        return _upload_error('No file selected.')

    file = request.files['excel_file']
    if not file.filename.lower().endswith(('.xlsx', '.xls')):
        return _upload_error('Invalid file format. Please upload .xlsx or .xls')

    restriction = assigned_plant_required() if current_user.role == 'SDC Coordinator' else None
    try:
        context = _get_upload_workspace()
        scoped = bool(request.form.get('batch'))
        if scoped and context['selected_batch'] != request.form.get('batch', type=int):
            raise WorkbookValidationError('The selected batch is not available to your account.')
        result = import_evaluations(file, restriction,
            allowed_student_ids={row['id'] for row in context['all_students']},
            expected_stage=context['selected_stage'])
        return _render_upload_workspace(**result)
    except (WorkbookValidationError, ValidationError) as error:
        return _upload_error(str(error))


def _workspace_scope():
    return assigned_plant_required() if current_user.role == 'SDC Coordinator' else None


def _get_upload_workspace():
    raw_stage = request.values.get('stage')
    try:
        stage = int(raw_stage) if raw_stage not in (None, '') else None
        if stage is not None:
            stage_info(stage)
    except ValueError as error:
        raise ValidationError('Select a valid training year and semester.') from error
    options = {'batch_no': request.values['batch_no']} if 'batch_no' in request.values else {}
    return get_workspace(_workspace_scope(), request.values.get('batch', type=int), stage,
                         request.values.get('show', 'pending'), request.values.get('page', 1, type=int), **options)


def _render_upload_workspace(**values):
    return render_template('upload_evaluations.html', workspace=_get_upload_workspace(),
                           batch_scoped=bool(request.values.get('batch') and request.values.get('batch_no')),
                           **{'success_count': None, 'error_rows': None, **values})


@evaluations_bp.post('/evaluations/upload-excel/promote')
@roles_required(*EVALUATION_MANAGEMENT_ROLES)
def promote_upload_batch():
    batch = request.form.get('batch', type=int)
    stage = request.form.get('stage', type=int)
    if batch is None or stage is None:
        raise ValidationError('Select a batch and course stage.')
    options = {'batch_no': request.form['batch_no']} if 'batch_no' in request.form else {}
    try:
        result = promote_batch_stage(batch, stage, _workspace_scope(), **options)
    except ValidationError as error:
        flash(error.message, 'error')
        if request.form.get('return_to') == 'batch':
            return redirect(url_for('evaluations.batch_evaluations', batch_year=batch,
                                    batch_no=request.form.get('batch_no', 'unassigned'), stage=stage), code=303)
        return redirect(url_for('evaluations.upload_evaluations_excel', batch=batch,
                                batch_no=request.form.get('batch_no'), stage=stage, show='all'), code=303)
    target = stage_info(stage + 1)['label'] if stage < 7 else 'programme completion'
    message = f"{result['promoted']} students moved to {target}."
    if result['skipped']:
        message += ' Skipped: ' + '; '.join(f'{reason}: {count}' for reason, count in result['skipped'].items()) + '.'
    flash(message, 'success')
    selected_stage = stage + 1 if result['promoted'] and stage < 7 else stage
    if request.form.get('return_to') == 'batch':
        return redirect(url_for('evaluations.batch_evaluations', batch_year=batch,
                                batch_no=request.form.get('batch_no', 'unassigned'), stage=selected_stage), code=303)
    return redirect(url_for('evaluations.upload_evaluations_excel', batch=batch, batch_no=request.form.get('batch_no'), stage=selected_stage), code=303)


@evaluations_bp.get('/evaluations/upload-excel/roster')
@roles_required(*EVALUATION_MANAGEMENT_ROLES)
def download_evaluation_roster():
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    context = _get_upload_workspace()
    if context['selected_batch'] is None:
        raise NotFoundError('No active batch is available.')
    rows = context['all_students']
    if request.args.get('remaining', '1') == '1':
        rows = [row for row in rows if not row['saved']]
    headers = ['Ticket No', 'Employee Name', 'Course Year', 'Semester',
               'Score Attendance', 'Score Suggestions', 'Score Projects', 'Score Recognitions',
               'Score Safety', 'Score Discipline', 'Score BITS Attendance', 'Score Equipment',
               'Score Shop Task', 'Score Function Output', 'Training Marks', 'BITS CGPA',
               'Department', 'Function', 'Reporting Manager', 'BC Number',
               'Rotation Start Date', 'Rotation End Date', 'Skills', 'Achievements']
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'Evaluations'
    sheet.append(headers)
    for row in rows:
        sheet.append([row['ticket_no'], row['employee_name'], context['stage']['year'],
                      context['stage']['semester']] + [None] * (len(headers) - 4))
    for cell in sheet[1]:
        cell.font = Font(name='Arial', bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='172554')
        cell.alignment = Alignment(wrap_text=True, vertical='center')
    sheet.row_dimensions[1].height = 36
    for index in range(1, len(headers) + 1):
        sheet.column_dimensions[get_column_letter(index)].width = 24 if index < 3 else 20
    sheet.freeze_panes = 'C2'
    sheet.auto_filter.ref = sheet.dimensions
    notes = workbook.create_sheet('Read Me')
    notes.append(['Batch', context['selected_batch']])
    notes.append(['Batch number', context.get('selected_batch_no')])
    notes.append(['Stage', context['stage']['label']])
    notes.append(['Students', len(rows)])
    notes.append(['Before upload', 'Training/OJT: fill once per course year. Next semester in that year: leave annual marks blank and fill BITS CGPA only. Year 1: leave Semester, BITS CGPA and Score BITS Attendance blank.'])
    notes.append(['Report fields', 'Blank report fields keep existing values. Dates: YYYY-MM-DD. Lists: semicolons or line breaks.'])
    notes.column_dimensions['A'].width = 24
    notes.column_dimensions['B'].width = 110
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return send_file(output, as_attachment=True,
                     download_name=f"LAKSHYA-{context['selected_batch']}-batch-{context.get('selected_batch_key', 'unassigned')}-stage-{context['selected_stage']}-roster.xlsx",
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@evaluations_bp.route('/evaluations/upload-excel/template')
@roles_required(*EVALUATION_MANAGEMENT_ROLES)
def download_evaluation_template():
    template_path = Path(__file__).resolve().parents[1] / 'outputs' / 'evaluation-upload-template' / 'evaluation-upload-template.xlsx'
    from copy import copy
    from io import BytesIO
    from openpyxl import load_workbook
    from openpyxl.worksheet.datavalidation import DataValidation

    workbook = load_workbook(template_path)
    report_headers = (
        'Course Year', 'Plant Location', 'Department', 'Function', 'Reporting Manager', 'BC Number',
        'Rotation Start Date', 'Rotation End Date', 'Skills', 'Achievements',
    )
    for sheet in workbook.worksheets:
        if sheet.cell(1, 1).value != 'Ticket No':
            continue
        existing_headers = {cell.value for cell in sheet[1]}
        for header in report_headers:
            if header in existing_headers:
                continue
            column = sheet.max_column + 1
            cell = sheet.cell(1, column, header)
            cell._style = copy(sheet.cell(1, column - 1)._style)
            sheet.column_dimensions[cell.column_letter].width = 24 if header not in ('Skills', 'Achievements') else 40
        status_columns = [cell.column for cell in sheet[1] if cell.value == 'Semester Status']
        for column in reversed(status_columns):
            sheet.delete_cols(column)
        sheet.data_validations.dataValidation = []
        for cell in sheet[1]:
            maximum = 10 if str(cell.value).startswith('Score ') or cell.value == 'BITS CGPA' else 100 if cell.value == 'Training Marks' else 7 if cell.value == 'Semester' else None
            if maximum is not None:
                validation = DataValidation(type='whole' if cell.value == 'Semester' else 'decimal', operator='between',
                                            formula1=1 if cell.value == 'Semester' else 0, formula2=maximum, allow_blank=True)
                validation.showErrorMessage = True
                sheet.add_data_validation(validation)
                validation.add(f'{cell.column_letter}2:{cell.column_letter}500')
        sheet.auto_filter.ref = sheet.dimensions
        year_column = next(cell.column_letter for cell in sheet[1] if cell.value == 'Course Year')
        year_validation = DataValidation(type='whole', operator='between', formula1=1, formula2=5, allow_blank=True)
        year_validation.errorTitle = 'Invalid course year'
        year_validation.error = 'Enter a whole number from 1 to 5.'
        year_validation.showErrorMessage = True
        sheet.add_data_validation(year_validation)
        year_validation.add(f'{year_column}2:{year_column}500')
    example = workbook['Example']
    header_map = {cell.value: cell.column for cell in example[1]}
    for row_number in range(2, example.max_row + 1):
        semester = example.cell(row_number, header_map['Semester']).value
        if isinstance(semester, (int, float)):
            example.cell(row_number, header_map['Course Year'], (int(semester) - 1) // 2 + 2)
    row_number = example.max_row + 1
    for header, value in {'Ticket No': 'EXAMPLE-TICKET', 'Course Year': 1,
                          'Training Marks': 68,
                          'Skills': 'Safety; Quality inspection'}.items():
        example.cell(row_number, header_map[header], value)
    for header, column in header_map.items():
        if header.startswith('Score ') and header != 'Score BITS Attendance':
            example.cell(row_number, column, 8)
    if 'Read Me' in workbook.sheetnames:
        workbook['Read Me'].append(['Annual marks', 'Training/OJT are saved once per course year. For another semester in that year, leave Training and all OJT cells blank; fill BITS CGPA only. Blank BITS preserves saved marks. Different annual marks require an explicit correction in the evaluation sheet.'])
        workbook['Read Me'].append(['Course Year', 'Year 1: Semester, BITS CGPA and Score BITS Attendance blank. Years 2/3/4/5: Semesters 1-2/3-4/5-6/7. Existing files without Course Year still import as semester records.'])
        workbook['Read Me'].append(['Rotation report fields', 'Optional. Blank report cells preserve saved values. Dates: YYYY-MM-DD or Excel dates. Supply both dates when setting an end date. Lists: semicolons or line breaks. Rotation period is calculated.'])
    for sheet in workbook.worksheets:
        if sheet.cell(1, 1).value != 'Ticket No':
            for row in sheet:
                for cell in row:
                    if isinstance(cell.value, str) and ('semester status' in cell.value.lower() or ('completed' in cell.value.lower() and 'ongoing' in cell.value.lower())):
                        cell.value = 'Uploads save marks only. Use Promote to next stage to advance students.'
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return send_file(output, as_attachment=True, download_name='LAKSHYA-evaluation-upload-template.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


def _student_batch_evaluation_url(student, stage):
    return url_for('evaluations.batch_evaluations',
                   batch_year=str(student['batch_year']) if student.get('batch_year') is not None else 'unassigned',
                   batch_no=str(student['batch_no']) if student.get('batch_no') is not None else 'unassigned',
                   stage=stage)


def _authorize_student(student_id):
    student = get_student_by_id(student_id)
    if not student:
        raise NotFoundError('Student not found.')
    authorize_student_plant(student)
    return student


def _upload_error(message):
    return _render_upload_workspace(
        error=message,
        success_count=None,
        error_rows=None,
    ), 400
