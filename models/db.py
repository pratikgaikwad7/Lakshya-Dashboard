"""PostgreSQL connections for the Flask backend (never browser credentials)."""
import json
import os

from dotenv import load_dotenv
from flask import current_app, has_app_context
import psycopg
from psycopg.rows import dict_row, tuple_row

load_dotenv()


class Connection(psycopg.Connection):
    """Keep the application's dictionary cursor interface using native row factories."""

    def cursor(self, *args, dictionary=False, **kwargs):
        kwargs.setdefault('row_factory', dict_row if dictionary else tuple_row)
        return super().cursor(*args, **kwargs)

    def start_transaction(self):
        self.execute('BEGIN')


def get_db_connection():
    def setting(name):
        return current_app.config.get(name) if has_app_context() else os.getenv(name)

    url = setting('DATABASE_URL')
    if not url:
        raise RuntimeError('DATABASE_URL must contain a PostgreSQL connection URL.')
    if not url.startswith(('postgresql://', 'postgres://')):
        raise RuntimeError('DATABASE_URL must use PostgreSQL.')
    # Session pooler or direct connection: the private application schema is not
    # exposed by Supabase Data API. Disable prepared statements for pooler support.
    return Connection.connect(
        url, connect_timeout=int(setting('DB_CONNECT_TIMEOUT') or 5),
        options='-c search_path=lakshya,pg_catalog', prepare_threshold=None,
    )


def decode_json(value, default=None):
    """Accept native JSONB values and serialized fixtures/import values."""
    if value is None:
        return default
    return json.loads(value) if isinstance(value, (str, bytes, bytearray)) else value
