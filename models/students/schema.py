from models.db import get_db_connection
from models.database_schema import initialize_database


def init_db():
    initialize_database()


def check_and_update_completion_status():
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        query = """
            UPDATE students 
            SET status = 'completed' 
            WHERE status = 'active' 
            AND end_date IS NOT NULL 
            AND end_date <= CURRENT_DATE
        """
        cursor.execute(query)
        conn.commit()
        return cursor.rowcount
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
