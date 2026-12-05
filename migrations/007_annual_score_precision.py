"""Keep fractional annual OJT marks exact in compatibility semester projections."""
from schemas.evaluations import OJT_FIELDS


def upgrade(cursor):
    cursor.execute('ALTER TABLE student_evaluations ' + ', '.join(
        f'MODIFY COLUMN {field} DECIMAL(5,2) DEFAULT 0' for field in OJT_FIELDS))
