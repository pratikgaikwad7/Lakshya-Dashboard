-- BITS can be present while annual Training/OJT is still pending.
-- Keep its visibility separate from the complete-semester/promotion marker.
ALTER TABLE lakshya.student_evaluations ADD COLUMN bits_saved_at TIMESTAMPTZ;
UPDATE lakshya.student_evaluations
SET bits_saved_at = COALESCE(marks_saved_at, updated_at)
WHERE marks_saved_at IS NOT NULL OR bits_cgpa <> 0;
