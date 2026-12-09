"""Shared calendar/LMS title classifiers, so every lane filters the same way."""
import re

# Whole-word "OH" (e.g. "Calvin's OH", "Manav AI OH", "OH - Room 301") or spelled out.
# Never a bare substring: "oh" occurs inside John, Joshua, Mohit, Johnson, Ohio...
_OFFICE_HOURS_RE = re.compile(r"\boh\b|\boffice\s*hours?\b|\bta\s+hours?\b|\bopen\s+office\b", re.IGNORECASE)


def is_office_hours(title: str) -> bool:
    """True if a calendar/CourseWorks title denotes (TA) office hours."""
    return bool(_OFFICE_HOURS_RE.search(title or ""))
