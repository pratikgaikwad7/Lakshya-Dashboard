from datetime import date

from exceptions import ValidationError
from models.students.helpers import normalize_plant_location


PLACEMENT_FIELDS = (
    ('plant_location', 'Plant location', 100),
    ('department', 'Department', 255),
    ('function', 'Function', 255),
    ('reporting_manager', 'Reporting manager', 255),
    ('bc_no', 'BC number', 100),
)


def validate_placement(form):
    values = {}
    for field, label, limit in PLACEMENT_FIELDS:
        value = form.get(field, '').strip()
        if field == 'plant_location':
            value = normalize_plant_location(value)
        if value and len(value) > limit:
            raise ValidationError(f'{label} must be at most {limit} characters.')
        values[field] = value or None

    try:
        start_text = form.get('start_date', '')
        start = date.fromisoformat(start_text) if start_text else None
        end_text = form.get('end_date', '')
        end = date.fromisoformat(end_text) if end_text else None
        if start and start.year < 1000:
            raise ValueError
    except ValueError as error:
        raise ValidationError('Enter valid rotation dates.') from error
    if end and not start:
        raise ValidationError('Enter a start date before adding an end date.')
    if end and end < start:
        raise ValidationError('Rotation end date cannot be earlier than the start date.')
    values.update(start_date=start, end_date=end)

    for field in ('skills', 'achievements'):
        lines = form.get(field, '').splitlines()
        entries = list(dict.fromkeys(line.strip() for line in lines if line.strip()))
        if len(entries) > 30 or any(len(entry) > 255 for entry in entries):
            raise ValidationError(f'Enter up to 30 {field}, each at most 255 characters.')
        values[field] = entries

    return values
