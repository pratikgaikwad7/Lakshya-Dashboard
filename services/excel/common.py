from math import isfinite

import pandas as pd

from exceptions import ValidationError


class WorkbookValidationError(ValidationError):
    """Raised when an uploaded workbook does not match the required format."""


def normalize_column_name(name):
    """Return the case/spacing-insensitive key used by existing imports."""
    return str(name).strip().lower().replace(" ", "").replace("_", "")


def safe_float(value, default=0.0):
    try:
        return float(value) if pd.notna(value) else default
    except Exception:
        return default


def validate_score(value, minimum, maximum, field_name):
    try:
        score = 0.0 if value is None or pd.isna(value) or str(value).strip() == '' else float(value)
    except (ValueError, TypeError, OverflowError):
        return None, f"{field_name} must be a number"
    if not isfinite(score) or score < minimum or score > maximum:
        return None, f"{field_name} must be {minimum}-{maximum}"
    return score, None
