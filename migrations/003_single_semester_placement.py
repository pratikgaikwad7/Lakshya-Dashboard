"""Keep one editable placement per semester and retain older rotation rows."""


def upgrade(cursor):
    cursor.execute("SHOW COLUMNS FROM student_placements LIKE 'superseded'")
    if not cursor.fetchone():
        cursor.execute("""
            ALTER TABLE student_placements ADD COLUMN superseded BOOLEAN NOT NULL DEFAULT FALSE
        """)

    cursor.execute("SHOW INDEX FROM student_placements WHERE Key_name = 'unique_current_placement'")
    if cursor.fetchall():
        return

    cursor.execute("""
        UPDATE student_placements AS older
        JOIN student_placements AS newer
          ON newer.student_id = older.student_id AND newer.semester = older.semester
         AND newer.start_date > older.start_date
        SET older.superseded = TRUE
    """)
    cursor.execute("""
        ALTER TABLE student_placements
            MODIFY COLUMN start_date DATE NULL,
            DROP INDEX unique_placement_start,
            ADD CHECK (end_date IS NULL OR start_date IS NOT NULL),
            ADD COLUMN current_semester INT GENERATED ALWAYS AS
                (CASE WHEN superseded = FALSE THEN semester ELSE NULL END) STORED,
            ADD UNIQUE KEY unique_current_placement (student_id, current_semester)
    """)
