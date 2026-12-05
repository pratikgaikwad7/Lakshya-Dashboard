import logging
from datetime import date, datetime
from numbers import Integral, Real
import re

import pandas as pd

from models.db import get_db_connection
from models.student_model import add_student, normalize_plant_location, update_student
from services.excel.common import WorkbookValidationError, normalize_column_name


REQUIRED_COLUMNS = ["Full Name", "Ticket No", "Gender"]
logger = logging.getLogger(__name__)


def import_students(file, plant_location_restriction=None, enforce_plant_restriction=False):
    """Import a student workbook and return the existing API result payload."""
    dataframe = pd.read_excel(file)
    return import_student_dataframe(dataframe, plant_location_restriction, enforce_plant_restriction)


def import_student_dataframe(dataframe, plant_location_restriction=None, enforce_plant_restriction=False):
    """Import mapped student rows; shared by uploads and approved source corrections."""
    prepared, failed_rows, skipped_count = prepare_student_rows(dataframe)

    connection = get_db_connection()
    cursor = connection.cursor()
    cursor.execute("SELECT id, ticket_no, plant_location, status FROM students")
    existing_students = {
        str(ticket_no).strip().casefold(): {"id": student_id, "plant_location": plant_location, "status": status}
        for student_id, ticket_no, plant_location, status in cursor.fetchall()
    }
    connection.close()

    inserted_count = 0
    updated_count = 0
    for row_number, payload in prepared:
        ticket_no = payload['ticket_no'].casefold()
        if enforce_plant_restriction:
            if payload["plant_location"] and payload["plant_location"] != plant_location_restriction:
                failed_rows.append(
                    f"Row {row_number}: Location mismatch. You cannot add students for "
                    f"{payload['plant_location']}."
                )
                continue
            payload["plant_location"] = plant_location_restriction

        existing_student = existing_students.get(ticket_no)
        if (
            existing_student
            and enforce_plant_restriction
            and normalize_plant_location(existing_student["plant_location"]) != plant_location_restriction
        ):
            failed_rows.append(
                f"Row {row_number}: Ticket No belongs to a student outside your assigned location."
            )
            continue

        try:
            if existing_student:
                payload["status"] = existing_student["status"]
                update_student(existing_student["id"], payload)
                updated_count += 1
            else:
                student_id = add_student(payload)
                inserted_count += 1
                existing_students[ticket_no] = {
                    "id": student_id,
                    "plant_location": payload["plant_location"],
                    "status": payload["status"],
                }
        except Exception as error:
            logger.exception("Student import failed at workbook row %s", row_number)
            failed_rows.append(f"Row {row_number}: Database operation failed.")

    return {
        "message": "Upload processed",
        "total_rows": len(dataframe),
        "inserted": inserted_count,
        "updated": updated_count,
        "skipped": skipped_count,
        "failed": len(failed_rows),
        "errors": failed_rows,
    }


# Exact aliases for the supplied legacy records and the current upload template.
# Columns outside this list, including Status, Batch No and marks, are ignored.
COLUMN_ALIASES = {
    'Full Name': ('Full Name', 'Full Name of Student'),
    'Ticket No': ('Ticket No', 'P. NO'),
    'Gender': ('Gender',),
    'Mobile No': ('Mobile No', 'Mobile Number'),
    'Email': ('Email', 'Email ID'),
    'Diploma Branch': ('Diploma Branch',),
    'Department': ('Department', 'Current department', 'Department 1'),
    'BC No': ('BC No', 'BC Number'),
    'Reporting Manager': ('Reporting Manager', 'Reporting Manager Name', 'Reporting Manager 1'),
    'Function': ('Function',),
    'Date of Joining': ('Date of Joining',),
    'Plant Location': ('Plant Location',),
    'Batch Year': ('Batch Year', 'Batch Year2'),
    'Bits Stream': ('Bits Stream',),
}
BASE_BATCH_YEAR = 2024  # Matches static/js/students/state.js.


def _column_key(value):
    # Some exported forms prefix headers with their question number.
    return normalize_column_name(re.sub(r'^\s*\d+\.\s*', '', str(value)))


def _optional_text(value):
    if value is None or pd.isna(value):
        return None
    if isinstance(value, Integral):
        return str(int(value))
    if isinstance(value, Real) and float(value).is_integer():
        return str(int(value))
    return str(value).strip() or None


def _batch_year(value):
    text = _optional_text(value)
    if text is None:
        return None
    try:
        year = int(text)
    except ValueError as error:
        raise ValueError('Batch Year must be YY or YYYY.') from error
    if 0 <= year <= 99:
        year += 2000
    if not BASE_BATCH_YEAR <= year <= 2099:
        raise ValueError('Batch Year must be from 2024 to 2099.')
    return year


def _joining_date(value):
    if value is None or pd.isna(value) or not str(value).strip():
        return None
    if isinstance(value, (datetime, date)):
        return value.strftime('%Y-%m-%d')
    text = str(value).strip()
    for pattern in ('%d/%m/%y', '%d/%m/%Y', '%d.%m.%Y', '%d.%m.%y',
                    '%d-%m-%Y', '%Y-%m-%d', '%Y-%m-%d %H:%M:%S'):
        try:
            return datetime.strptime(text, pattern).strftime('%Y-%m-%d')
        except ValueError:
            pass
    raise ValueError('Date of Joining must be a valid DD/MM/YY, DD.MM.YYYY or YYYY-MM-DD date.')


def prepare_student_rows(dataframe):
    """Validate/map source rows without accessing or changing the database."""
    columns = {}
    for column in dataframe.columns:
        columns.setdefault(_column_key(column), []).append(column)
    mapped = {}
    for standard, aliases in COLUMN_ALIASES.items():
        matches = list(dict.fromkeys(column for alias in aliases
                                    for column in columns.get(_column_key(alias), [])))
        if len(matches) > 1:
            raise WorkbookValidationError(f'Ambiguous columns for {standard}. Keep one matching column.')
        if matches:
            mapped[standard] = matches[0]
    missing = [field for field in REQUIRED_COLUMNS if field not in mapped]
    if missing:
        raise WorkbookValidationError(f"Missing required columns: {', '.join(missing)}")
    prepared, errors, skipped, seen = [], [], 0, set()
    for row_number, (_, row) in enumerate(dataframe.iterrows(), 2):
        def value(field):
            return row[mapped[field]] if field in mapped else None
        # Ignore formatting, footers and notes outside the selected source fields.
        if all(_optional_text(value(field)) is None for field in mapped):
            skipped += 1
            continue
        missing = [field for field in REQUIRED_COLUMNS if not _optional_text(value(field))]
        if missing:
            errors.append(f"Row {row_number}: Missing fields - {', '.join(missing)}")
            continue
        ticket = _optional_text(value('Ticket No'))
        if ticket.casefold() in seen:
            errors.append(f'Row {row_number}: Duplicate Ticket No in workbook.')
            continue
        seen.add(ticket.casefold())
        try:
            year = _batch_year(value('Batch Year'))
            joining = _joining_date(value('Date of Joining'))
        except ValueError as error:
            errors.append(f'Row {row_number}: {error}')
            continue
        name = _optional_text(value('Full Name')).split()
        payload = {
            'first_name': name[0], 'middle_name': ' '.join(name[1:-1]),
            'surname': name[-1] if len(name) > 1 else '', 'ticket_no': ticket,
            'gender': _optional_text(value('Gender')),
            'mobile_no': _optional_text(value('Mobile No')) or '',
            'email': _optional_text(value('Email')),
            'diploma_branch': _optional_text(value('Diploma Branch')),
            'department': _optional_text(value('Department')),
            'bc_no': _optional_text(value('BC No')),
            'reporting_manager': _optional_text(value('Reporting Manager')),
            'function': _optional_text(value('Function')),
            'date_of_joining': joining,
            'plant_location': normalize_plant_location(_optional_text(value('Plant Location'))),
            'batch_year': year, 'batch_no': year - BASE_BATCH_YEAR + 1 if year else None,
            'status': 'active', 'bits_stream': _optional_text(value('Bits Stream')),
        }
        prepared.append((row_number, payload))
    return prepared, errors, skipped
