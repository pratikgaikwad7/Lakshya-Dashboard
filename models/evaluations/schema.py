import logging
from models.db import get_db_connection
from models.database_schema import initialize_database

logger = logging.getLogger(__name__)

def init_evaluation_db():
    initialize_database()

def create_initial_evaluation(student_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        query = """
            INSERT INTO student_evaluations (student_id, semester, semester_status)
            VALUES (%s, 1, 'ongoing') ON CONFLICT (student_id, semester) DO NOTHING
        """
        cursor.execute(query, (student_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        logger.exception("Could not create the initial evaluation for student %s", student_id)
        raise
    finally:
        conn.close()
