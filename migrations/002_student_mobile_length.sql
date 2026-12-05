-- Preserve source records containing two contact numbers without truncation.
ALTER TABLE lakshya.students ALTER COLUMN mobile_no TYPE VARCHAR(100);
