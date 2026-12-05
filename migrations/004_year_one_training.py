"""Store first-year training independently from the seven BITS semesters."""


def upgrade(cursor):
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS student_year_one_training (
            student_id INT PRIMARY KEY,
            training_marks DECIMAL(5,2) NOT NULL DEFAULT 0,
            scores JSON NOT NULL,
            rotation JSON NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'ongoing',
            revision INT NOT NULL DEFAULT 1,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
            CHECK (training_marks BETWEEN 0 AND 100),
            CHECK (status IN ('ongoing', 'completed'))
        ) ENGINE=InnoDB
    ''')
