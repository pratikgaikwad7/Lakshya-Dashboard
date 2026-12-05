import datetime
import re

def normalize_plant_location(loc):
    """Store plant type first: Pune CV / CV Pune / Pune_CV -> CV_Pune."""
    if not loc:
        return None
    parts = str(loc).strip().replace('_', ' ').split()
    if not parts:
        return None
    locations, types = [], []
    index = 0
    while index < len(parts):
        word = parts[index].upper()
        if re.fullmatch(r'(CV|PV)\d*', word):
            if word in ('CV', 'PV') and index + 1 < len(parts) and parts[index + 1].isdigit():
                word += parts[index + 1]
                index += 1
            types.append(word)
        else:
            locations.append(parts[index].capitalize())
        index += 1
    return '_'.join([*types, *locations])

def calculate_end_date(doj_str):
    """Calculates end date as DOJ + 5 years."""
    if not doj_str:
        return None
    try:
        doj_str = str(doj_str).strip()
        
        if isinstance(doj_str, datetime.date):
            doj = doj_str
        else:
            doj = datetime.datetime.strptime(doj_str, '%Y-%m-%d').date()
            
        try:
            end_date = doj.replace(year=doj.year + 5)
        except ValueError:
            end_date = doj.replace(year=doj.year + 5, day=28)
        return end_date
    except ValueError:
        return None



def registration_rotation(data):
    """Snapshot registration placement without claiming Year 1 marks were saved."""
    return {
        **{field: data.get(field) or None for field in
           ('department', 'function', 'reporting_manager', 'bc_no')},
        'plant_location': normalize_plant_location(data.get('plant_location')),
        'start_date': None, 'end_date': None, 'skills': [], 'achievements': [],
    }
