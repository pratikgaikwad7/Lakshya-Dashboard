from flask import Blueprint, jsonify, render_template, request, redirect, url_for
from flask_login import current_user

from extensions import limiter
from exceptions import NotFoundError, ValidationError
from models.evaluation_batches import get_evaluation_batches
from security.access import (
    STUDENT_MANAGEMENT_ROLES,
    assigned_plant_required,
    roles_required,
)
from services.excel.student_import import import_students
from services.student_service import (
    create_student,
    delete_existing_student,
    list_students,
    student_filter_options,
    update_existing_student,
)


students_bp = Blueprint('students', __name__)


@students_bp.route('/students')
@roles_required(*STUDENT_MANAGEMENT_ROLES)
def index():
    restriction = assigned_plant_required() if current_user.role == 'SDC Coordinator' else None
    batches = get_evaluation_batches(restriction)
    year, number = request.args.get('year'), request.args.get('batch_no')
    filters = {key: value for key, value in request.args.items() if key not in ('tab', 'year', 'batch_no')}
    if year and number:
        return redirect(url_for('students.batch_students', batch_year=year, batch_no=number, **filters))
    if year:
        batches = [batch for batch in batches if batch['year_key'] == year]
    if number:
        batches = [batch for batch in batches if batch['batch_key'] == number]
    return render_template(
        'student_batches.html',
        active_tab='completed' if request.args.get('tab') == 'completed' else 'ongoing',
        ongoing_batches=[batch for batch in batches if not batch['completed']],
        completed_batches=[batch for batch in batches if batch['completed']],
        batch_link_filters=filters,
        batch_tab_filters={key: value for key, value in request.args.items() if key != 'tab'},
    )


@students_bp.get('/students/all')
@roles_required(*STUDENT_MANAGEMENT_ROLES)
def all_students():
    if current_user.role == 'SDC Coordinator':
        assigned_plant_required()
    return render_template(
        'students.html',
        can_view_evaluations=True,
    )


@students_bp.get('/students/batches/<batch_year>/<batch_no>')
@roles_required(*STUDENT_MANAGEMENT_ROLES)
def batch_students(batch_year, batch_no):
    restriction = assigned_plant_required() if current_user.role == 'SDC Coordinator' else None
    batch = next((batch for batch in get_evaluation_batches(restriction)
                  if batch['year_key'] == batch_year and batch['batch_key'] == batch_no), None)
    if batch is None:
        raise NotFoundError('This batch is not available to your account.')
    return render_template('students.html', can_view_evaluations=True, batch=batch)


@students_bp.route('/api/students/filters', methods=['GET'])
@roles_required(*STUDENT_MANAGEMENT_ROLES)
def api_get_filters():
    return jsonify(student_filter_options())


@students_bp.route('/api/students', methods=['GET'])
@roles_required(*STUDENT_MANAGEMENT_ROLES)
def api_get_students():
    filters = {
        'plant_location': request.args.get('location'),
        'year': request.args.get('year'),
        'department': request.args.get('department'),
        'batch_no': request.args.get('batch_no'),
        'function': request.args.get('function'),
        'bits_stream': request.args.get('bits_stream'),
        'student_status': request.args.get('student_status'),
        'employee_name': request.args.get('employee_name'),
        'ticket_no': request.args.get('ticket_no'),
        'branch': request.args.get('branch'),
        'gender': request.args.get('gender'),
        'reporting_manager': request.args.get('reporting_manager'),
    }
    filters = {key: value for key, value in filters.items() if value}
    if 'cohort_year' in request.args or 'cohort_batch' in request.args:
        for key in ('cohort_year', 'cohort_batch'):
            value = request.args.get(key, '')
            if value == 'unassigned':
                filters[key] = None
            elif value.isascii() and value.isdigit() and len(value) <= 4:
                filters[key] = int(value)
            else:
                raise ValidationError('Select a valid batch year and number.')
        filters.pop('year', None)
        filters.pop('batch_no', None)
    return jsonify(list_students(filters))


@students_bp.route('/api/students', methods=['POST'])
@roles_required(*STUDENT_MANAGEMENT_ROLES)
def api_add_student():
    student_id = create_student(request.get_json(silent=True))
    return jsonify({'success': True, 'id': student_id}), 201


@students_bp.route('/api/students/<int:student_id>', methods=['PUT'])
@roles_required(*STUDENT_MANAGEMENT_ROLES)
def api_update_student(student_id):
    update_existing_student(student_id, request.get_json(silent=True))
    return jsonify({'success': True}), 200


@students_bp.route('/api/students/<int:student_id>', methods=['DELETE'])
@roles_required(*STUDENT_MANAGEMENT_ROLES)
def api_delete_student(student_id):
    delete_existing_student(student_id)
    return jsonify({'success': True}), 200


@students_bp.route('/api/students/upload-excel', methods=['POST'])
@roles_required(*STUDENT_MANAGEMENT_ROLES)
@limiter.limit("10 per hour")
def upload_excel():
    if 'file' not in request.files or request.files['file'].filename == '':
        return jsonify({'error': 'No file selected.', 'code': 'validation_error'}), 400

    file = request.files['file']
    if not file.filename.lower().endswith(('.xlsx', '.xls')):
        return jsonify({'error': 'Invalid file type. Only .xlsx or .xls allowed.', 'code': 'validation_error'}), 400

    is_coordinator = current_user.role == 'SDC Coordinator'
    restriction = assigned_plant_required() if is_coordinator else None
    return jsonify(import_students(
        file,
        plant_location_restriction=restriction,
        enforce_plant_restriction=is_coordinator,
    )), 200
