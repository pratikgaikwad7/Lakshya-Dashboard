"""Add independent, dated semester placements without backfilling history."""


def upgrade(cursor):
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS student_placements (
            id INT AUTO_INCREMENT PRIMARY KEY,
            student_id INT NOT NULL,
            semester INT NOT NULL,
            plant_location VARCHAR(100),
            department VARCHAR(255),
            `function` VARCHAR(255),
            reporting_manager VARCHAR(255),
            bc_no VARCHAR(100),
            start_date DATE NOT NULL,
            end_date DATE,
            skills JSON NOT NULL,
            achievements JSON NOT NULL,
            revision INT NOT NULL DEFAULT 1,
            UNIQUE KEY unique_placement_start (student_id, semester, start_date),
            FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
            CHECK (semester BETWEEN 1 AND 7),
            CHECK (end_date IS NULL OR end_date >= start_date)
        ) ENGINE=InnoDB
    """)
