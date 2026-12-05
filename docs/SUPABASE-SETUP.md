# Fresh Supabase PostgreSQL setup

The backend now uses psycopg 3 and PostgreSQL only. MySQL connection settings and
connector support were removed. No legacy students, marks, accounts or dummy data
are imported. The old MySQL server/data are untouched.

## Connect the project

1. Create a new Supabase project on your Free organization. Choose a region near
   your application and set a strong database password yourself.
2. Open **Connect → Session pooler**, port **5432**. Copy the URI into local `.env`
   as `DATABASE_URL`. URL-encode the password, append `?sslmode=require`, and keep
   this value server-side. Do not send passwords in chat or commit `.env`.
3. Keep your existing `SECRET_KEY`. Set `AUTO_CREATE_ADMIN=false` for explicit
   account creation. Remove unused `DB_HOST`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`
   entries from your local environment when convenient; they are never read.
4. Install dependencies, initialize tables, then create a new Admin:

   ```bash
   python3 -m pip install -r requirements.txt
   python3 -m scripts.init_database
   flask --app app create-admin
   python3 app.py
   ```

The CLI prompts for the Admin password privately. Existing MySQL users do not
exist in the new database. The schema starts empty and uploads create new data.
No Supabase Auth or public API key is required: Flask login, role checks and
plant access remain in place.

## Schema and access

`migrations/001_postgresql_schema.sql` is the canonical baseline. Run it through
the migration command above: the runner wraps the whole file in a transaction,
serializes initializers with an advisory lock, and records it in
`lakshya.schema_migrations`. Repeated runs skip already applied files. If using
SQL Editor manually, wrap the file in `BEGIN; ... COMMIT;` and subsequently mark
that exact migration applied; the CLI is preferred to avoid bookkeeping errors.

All seven application tables, including the migration ledger, are in private
`lakshya`, not `public`. Do **not** add `lakshya` to Data API exposed schemas or
grant schema access to `anon`/`authenticated`. The backend connects using the
project's database credentials. Only the backend may access tables; browser
access continues through authenticated Flask routes. `public` and Supabase
internal schemas are not modified. Connection search path uses this fixed
private schema and `pg_catalog`; use direct connections or session pooling,
not transaction pooling.

The six domain tables are `students`, `users`, `student_evaluations`,
`student_placements`, `student_year_one_training`, `student_annual_training`.
Year 1 Training/OJT remains separate; Years 2–5 annual Training/OJT remains
canonical, with semester BITS and synchronized report projections. Uploads do
not promote trainees. Promotion continues to require saved marks and advances
one stage only. Generated totals use decimal arithmetic; ticket/username
uniqueness and searches remain case insensitive.

## Validation

Run regular tests with `APP_ENV=testing python3 -m unittest discover -s tests -q`.
Real persistence tests additionally require `LAKSHYA_TEST_DATABASE_URL` pointing
to a disposable database named `lakshya_test_*`. They clear application tables:
never provide a real project URL for integration tests.

Validation completed: 124 tests passed, including eight real PostgreSQL integration
cases and a complete Year 1 → Semester 7 progression. Python compilation and
`git diff --check` also passed. Supabase project `shurhthrhslaakaqphky` (Lakshya Dashboard, Mumbai) was
created on 2026-12-05. The baseline and migration ledger were applied through
SQL Editor in one transaction. All seven tables were verified; student/user/
evaluation counts are zero, and anon/authenticated schema usage is false.
Application connection was verified after local DATABASE_URL configuration.
Admin bootstrap and authenticated login passed; /admin-dashboard, /evaluations
and /evaluations/upload-excel returned HTTP 200 against Supabase. The local app
was started on 127.0.0.1:5001 and its login page returned HTTP 200.
Earlier regression validation used a disposable PostgreSQL 16.14 cluster, not MySQL.
Reviewed against PostgreSQL 16 and installed psycopg 3.3.6. Reference documentation:
[Supabase connections](https://supabase.com/docs/guides/database/connecting-to-postgres),
[custom schema exposure](https://supabase.com/docs/guides/api/using-custom-schemas),
[Psycopg row factories](https://www.psycopg.org/psycopg3/docs/advanced/rows.html).
Sanji routed architecture, secure-development and code-review-and-testing checks;
Supabase skill and PostgreSQL best practices guided private-schema and connection choices.

## Component display and submission markers

Batch lists show Training /100, OJT /100 and BITS CGPA /10. For Year 1,
the nine-score OJT total (/90) is normalized to /100 for this list only;
the source scores and weighted report formulas remain unchanged.
`student_evaluations.bits_saved_at` tracks a submitted CGPA independently of
`marks_saved_at`, which continues to gate complete semester records/progression.
A saved zero CGPA is displayed as zero; an unsubmitted CGPA stays blank. Annual
marks are displayed only when their submission exists. Weighted totals remain
labelled separately. Apply migrations before restarting an updated checkout.

Annual OJT-only imports retain the ten real competency scores and verify their
sum against the source /100 total. Pending annual Training is represented by
NULL in `student_annual_training.training_marks`, so the list displays a dash,
not an invented zero. Annual synchronization preserves semester Training until
it is supplied. Completing an academic year still requires the pending Training marks;
existing BITS submissions and Year 1 history are independent.

## Semester and annual progression

Semester BITS submissions are independent of annual Training/OJT. Semesters
1→2, 3→4 and 5→6 require only saved BITS marks (zero is valid). Transitions
2→3, 4→5, 6→7 and final Semester 7 completion additionally require that year's
annual Training and OJT. Year 1 still requires its own Training/OJT record.
Batch and individual actions share the same checks. Missing required marks
block a batch atomically; uploads never promote students automatically.
Annual fields in the editor are optional until explicitly enabled for year-end
entry. Existing annual marks remain protected by revision checks.

## Year 1 registration report

`students.year_one_rotation` snapshots the plant, manager, department, function
and BC number at registration. This is report history, not a submitted marks
record. Creating a student does not create Year 1 scores or make them eligible
for promotion. New Year 1 marks imports inherit that snapshot when rotation
fields are omitted. Later current-profile edits do not rewrite the snapshot.
Migration 006 initializes existing snapshots and fills only missing Year 1
rotation values, preserving existing report values, scores, statuses and mark
timestamps. Unknown rotation dates/skills/achievements are not invented.

Year 1 also supports OJT-only imports with `training_marks=NULL`. These records
show supplied OJT while Training remains a dash, and are not eligible for Year 2
promotion until Training is supplied. OJT-only updates preserve any previously
saved Training mark. Year 1 submission readiness checks actual Training and all
nine competency fields, rather than treating any report row as complete.
