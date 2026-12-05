from datetime import date, datetime

import pandas as pd

from exceptions import ValidationError
from schemas.placements import validate_placement

from models.evaluation_model import bulk_upsert_evaluations
from models.student_model import get_student_ticket_id_map
from services.excel.common import WorkbookValidationError, normalize_column_name, validate_score


COLUMN_MAPPING = {
    "ticketno": "ticket_no", "employeename": "employee_name",
    "courseyear": "course_year", "year": "course_year",
    "semester": "semester", "semesterstatus": "semester_status",
    "scoreattendance": "score_attendance", "scoresuggestions": "score_suggestions",
    "scoreprojects": "score_projects", "scorerecognitions": "score_recognitions",
    "scoresafety": "score_safety", "scorediscipline": "score_discipline",
    "scorebitsattendance": "score_bits_attendance", "scoreequipment": "score_equipment",
    "scoreshoptask": "score_shop_task", "scorefunctionoutput": "score_function_output",
    "trainingmarks": "training_marks", "bitscgpa": "bits_cgpa",
    "plantlocation": "plant_location", "department": "department",
    "function": "function", "reportingmanager": "reporting_manager",
    "bcnumber": "bc_no", "bcno": "bc_no",
    "rotationstartdate": "start_date", "rotationenddate": "end_date",
    "skills": "skills", "skillset": "skills", "achievements": "achievements",
}
OJT_FIELDS = [
    "score_attendance", "score_suggestions", "score_projects", "score_recognitions",
    "score_safety", "score_discipline", "score_bits_attendance", "score_equipment",
    "score_shop_task", "score_function_output",
]


def import_evaluations(file, plant_location_restriction=None, allowed_student_ids=None, expected_stage=None):
    """Validate and persist an evaluation workbook."""
    dataframe = pd.read_excel(file)
    dataframe.columns = [normalize_column_name(column) for column in dataframe.columns]
    dataframe.rename(
        columns={column: COLUMN_MAPPING[column] for column in dataframe.columns if column in COLUMN_MAPPING},
        inplace=True,
    )

    missing_columns = [column for column in ("ticket_no", "semester") if column not in dataframe.columns]
    if missing_columns:
        raise WorkbookValidationError(f"Missing required columns: {', '.join(missing_columns)}")

    ticket_map = get_student_ticket_id_map(
        plant_location=plant_location_restriction,
        active_only=True,
    )
    valid_records = []
    error_rows = []
    seen_records = set()

    for index, row in dataframe.iterrows():
        row_number = index + 2
        ticket_no = str(row["ticket_no"]).strip()
        if ticket_no not in ticket_map:
            error_rows.append(_error(row_number, ticket_no, "Ticket No not found in system"))
            continue

        if allowed_student_ids is not None and ticket_map[ticket_no] not in allowed_student_ids:
            error_rows.append(_error(row_number, ticket_no, 'Student does not belong to the selected active batch'))
            continue
        raw_year = row.get('course_year')
        try:
            year = float(raw_year) if pd.notna(raw_year) and str(raw_year).strip() else None
            if year is not None and (not year.is_integer() or not 1 <= year <= 5):
                raise ValueError
        except (TypeError, ValueError, OverflowError):
            error_rows.append(_error(row_number, ticket_no, 'Course Year must be 1-5'))
            continue
        is_year_one = year == 1
        raw_semester = row['semester']
        if is_year_one:
            if pd.notna(raw_semester) and str(raw_semester).strip():
                error_rows.append(_error(row_number, ticket_no, 'Leave Semester blank for Year 1'))
                continue
            semester = None
        else:
            try:
                number = float(raw_semester)
                semester = int(number) if number.is_integer() else None
            except (ValueError, TypeError, OverflowError):
                semester = None
            if semester is None or not 1 <= semester <= 7:
                error_rows.append(_error(row_number, ticket_no, 'Semester must be 1-7 for Years 2-5'))
                continue
            if year is not None and year != (semester - 1) // 2 + 2:
                error_rows.append(_error(row_number, ticket_no, 'Course Year does not match Semester'))
                continue

        if expected_stage is not None and (0 if is_year_one else semester) != expected_stage:
            error_rows.append(_error(row_number, ticket_no, 'Row does not match the selected course year and semester'))
            continue
        # Legacy status columns are ignored. Only explicit promotion changes status.
        record = {"student_id": ticket_map[ticket_no], "semester": semester, "semester_status": "ongoing"}
        def cell_supplied(field):
            value = row.get(field)
            return value is not None and pd.notna(value) and str(value).strip() != ''
        record['annual_submitted'] = any(cell_supplied(field) for field in [*OJT_FIELDS, 'training_marks'])
        record['bits_submitted'] = cell_supplied('bits_cgpa')
        if is_year_one:
            record['record_type'] = 'year_one'
        has_error = False
        for field in OJT_FIELDS:
            score, error = validate_score(row.get(field), 0, 10, field) if field in row else (0, None)
            if error:
                error_rows.append(_error(row_number, ticket_no, error))
                has_error = True
                break
            record[field] = score
        if has_error:
            continue

        for field, maximum in (("training_marks", 100), ("bits_cgpa", 10)):
            score, error = validate_score(row.get(field), 0, maximum, field) if field in row else (0, None)
            if error:
                error_rows.append(_error(row_number, ticket_no, error))
                has_error = True
                break
            record[field] = score
        if is_year_one and not has_error:
            if record['bits_cgpa'] or record['score_bits_attendance']:
                error_rows.append(_error(row_number, ticket_no, 'Leave BITS CGPA and Score BITS Attendance blank for Year 1'))
                continue
            record.pop('bits_cgpa')
            record.pop('score_bits_attendance')
        if not has_error:
            try:
                placement = _placement_values(row)
            except ValidationError as error:
                error_rows.append(_error(row_number, ticket_no, error.message))
                continue
            if placement:
                record['placement'] = placement
            key = (record['student_id'], record['semester'])
            if key in seen_records:
                error_rows.append(_error(row_number, ticket_no, 'Duplicate student and course stage in this workbook'))
                continue
            seen_records.add(key)
            valid_records.append(record)

    success_count = bulk_upsert_evaluations(valid_records) if valid_records else 0
    return {"success_count": success_count, "error_rows": error_rows, "total_rows": len(dataframe)}


def _error(row, ticket_no, reason):
    return {"row": row, "ticket_no": ticket_no, "reason": reason}


PLACEMENT_COLUMNS = (
    'plant_location', 'department', 'function', 'reporting_manager', 'bc_no',
    'start_date', 'end_date', 'skills', 'achievements',
)


def _placement_values(row):
    """Nonblank cells update rotation fields; omitted/blank cells preserve them."""
    provided = {}
    for field in PLACEMENT_COLUMNS:
        value = row.get(field)
        if value is None or pd.isna(value) or not str(value).strip():
            continue
        if field in ('start_date', 'end_date'):
            if isinstance(value, (datetime, date)):
                value = value.strftime('%Y-%m-%d')
            else:
                try:
                    value = date.fromisoformat(str(value).strip()).isoformat()
                except ValueError as error:
                    raise ValidationError('Rotation dates must be Excel dates or YYYY-MM-DD.') from error
        elif field in ('skills', 'achievements'):
            value = str(value).replace(';', '\n')
        else:
            value = str(value).strip()
        provided[field] = value
    if not provided:
        return {}
    validated = validate_placement(provided)
    return {field: validated[field] for field in provided}
