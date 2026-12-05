-- Year 1 OJT can be supplied before Training; NULL is unsupplied, not zero.
ALTER TABLE lakshya.student_year_one_training ALTER COLUMN training_marks DROP NOT NULL;
