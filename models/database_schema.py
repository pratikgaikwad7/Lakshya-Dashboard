"""Transactional SQL migrations for the private PostgreSQL application schema."""
from pathlib import Path
from models.db import get_db_connection

MIGRATION_ROOT = Path(__file__).resolve().parents[1] / 'migrations'


def initialize_database():
    with get_db_connection() as connection, connection.cursor() as cursor:
        # Serialize initializers, including two workers starting simultaneously.
        cursor.execute('SELECT pg_advisory_xact_lock(702513941)')
        cursor.execute('CREATE SCHEMA IF NOT EXISTS lakshya')
        cursor.execute('REVOKE ALL ON SCHEMA lakshya FROM PUBLIC')
        cursor.execute('''CREATE TABLE IF NOT EXISTS lakshya.schema_migrations (
            filename VARCHAR(255) PRIMARY KEY,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        )''')
        cursor.execute('SELECT filename FROM lakshya.schema_migrations')
        applied = {row[0] for row in cursor.fetchall()}
        for path in sorted(MIGRATION_ROOT.glob('[0-9]*_*.sql')):
            if path.name not in applied:
                cursor.execute(path.read_text(), prepare=False)
                cursor.execute('INSERT INTO lakshya.schema_migrations(filename) VALUES (%s)', (path.name,))
