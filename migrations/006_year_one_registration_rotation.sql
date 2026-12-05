-- Registration placement belongs to Year 1, independent of saved marks.
ALTER TABLE lakshya.students ADD COLUMN year_one_rotation JSONB NOT NULL DEFAULT '{}'::jsonb;
UPDATE lakshya.students SET year_one_rotation = jsonb_build_object(
    'plant_location',plant_location,'department',department,'function',"function",
    'reporting_manager',reporting_manager,'bc_no',bc_no,
    'start_date',NULL,'end_date',NULL,'skills','[]'::jsonb,'achievements','[]'::jsonb
);
-- Fill missing report fields once; preserve populated history and all marks/status.
UPDATE lakshya.student_year_one_training y
SET rotation = s.year_one_rotation || jsonb_strip_nulls(y.rotation), revision = y.revision + 1
FROM lakshya.students s
WHERE s.id=y.student_id
  AND y.rotation IS DISTINCT FROM (s.year_one_rotation || jsonb_strip_nulls(y.rotation));
