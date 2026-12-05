-- Keep student locations, account scopes and historical rotation locations aligned.
-- No CV/PV designation is inferred for locations that do not already have one.
UPDATE lakshya.students
SET plant_location = regexp_replace(plant_location, '^(.+)[_[:space:]]((CV|PV)[0-9]*)$', '\2_\1', 'i')
WHERE plant_location ~* '^(.+)[_[:space:]]((CV|PV)[0-9]*)$';
UPDATE lakshya.users
SET plant_location = regexp_replace(plant_location, '^(.+)[_[:space:]]((CV|PV)[0-9]*)$', '\2_\1', 'i')
WHERE plant_location ~* '^(.+)[_[:space:]]((CV|PV)[0-9]*)$';
UPDATE lakshya.student_placements
SET plant_location = regexp_replace(plant_location, '^(.+)[_[:space:]]((CV|PV)[0-9]*)$', '\2_\1', 'i'), revision = revision + 1
WHERE plant_location ~* '^(.+)[_[:space:]]((CV|PV)[0-9]*)$';
UPDATE lakshya.student_year_one_training
SET rotation = jsonb_set(rotation, '{plant_location}', to_jsonb(regexp_replace(rotation->>'plant_location', '^(.+)[_[:space:]]((CV|PV)[0-9]*)$', '\2_\1', 'i'))),
    revision = revision + 1
WHERE rotation->>'plant_location' ~* '^(.+)[_[:space:]]((CV|PV)[0-9]*)$';
