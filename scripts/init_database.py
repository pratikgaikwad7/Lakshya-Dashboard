"""Initialize a fresh PostgreSQL database, without importing legacy data."""
from scripts.apply_migrations import main

if __name__ == '__main__':
    main()
