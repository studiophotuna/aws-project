"""Calculated ("Formulated") columns.

The exact business rules were not specified yet, so each formula below is a
clearly-marked assumption that can be changed in one place.
"""
from datetime import date, datetime

from places import place

DATE_FMT = "%d/%m/%Y"   # how dates are shown and typed (DD/MM/YYYY)

# ASSUMPTION: a task is flagged "Closing soon" when the window closes within N days.
BWC_WARNING_DAYS = 7


def parse_date(value):
    """Accept DD/MM/YYYY, DD,MM,YYYY, DD-MM-YYYY or ISO YYYY-MM-DD. Returns date or None."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    for fmt in ("%d/%m/%Y", "%d,%m,%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"'{s}' is not a valid date (use DD/MM/YYYY)")


def fmt_date(d):
    return d.strftime(DATE_FMT) if d else ""


def apply_formulas(data, destination_lookup, today=None):
    """Fill formula fields in `data` (dict of key -> stored value) in place.

    destination_lookup: dict keyed by upper-cased destination country with
    {"region", "country_abbreviation", "country"}.
    """
    today = today or date.today()

    # Week = ISO week number of the WL Date
    wl = _safe(data.get("wl_date"))
    data["week"] = str(wl.isocalendar()[1]) if wl else ""

    # BWC = the Billing Window Close Date (imported from its separate file)
    bwc_date = _safe(data.get("bwc_date"))
    data["bwc"] = bwc_date.isoformat() if bwc_date else ""

    # Region / Country Abbreviation / Country from the destination lookup table
    dest = (data.get("destination_country") or "").strip().upper()
    # The team's lookup table wins; otherwise the built-in table reads airport codes (SIN, NRT...), ISO codes and names
    match = destination_lookup.get(dest) or place(dest)
    data["region"] = match.get("region", "")
    data["country_abbreviation"] = match.get("country_abbreviation", "")
    data["country"] = match.get("country", "")
    # Country Code follows the destination's abbreviation
    data["country_code"] = data["country_abbreviation"]
    return data


def bwc_status(value, today=None):
    """Urgency of a BWC date, used for colour and the BWC filter."""
    d = _safe(value)
    if not d:
        return ""
    days_left = (d - (today or date.today())).days
    if days_left < 0:
        return "Closed"
    if days_left <= BWC_WARNING_DAYS:
        return "Closing within 7 days"
    return "Open"


def _safe(value):
    try:
        return parse_date(value)
    except ValueError:
        return None
