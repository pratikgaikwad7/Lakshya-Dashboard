"""Apply transactional migrations to the configured PostgreSQL database."""
from models.database_schema import initialize_database


def main():
    initialize_database()
    print('PostgreSQL migrations applied successfully.')


if __name__ == '__main__':
    main()
