-- OJT may arrive before annual Training. NULL means Training not submitted;
-- zero remains a valid, explicitly supplied mark.
ALTER TABLE lakshya.student_annual_training ALTER COLUMN training_marks DROP NOT NULL;
