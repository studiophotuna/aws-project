"""Calculated ("Formulated") columns.

The exact business rules were not specified yet, so each formula below is a
clearly-marked assumption that can be changed in one place.
"""
from datetime import date, datetime, timedelta

DATE_FMT = "%d/%m/%Y"   # how dates are shown and typed (DD/MM/YYYY)

# ASSUMPTION: the billing window closes this many days after the latest
# milestone date (Last POD/ATD, ATH, SPC, RIW). Change to the real rule.
BILLING_WINDOW_DAYS = 60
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

    # Billing Window Close Date = latest milestone + BILLING_WINDOW_DAYS
    milestones = [_safe(data.get(k)) for k in ("last_pod_atd", "last_ath", "last_spc", "last_riw")]
    milestones = [m for m in milestones if m]
    bwc_date = max(milestones) + timedelta(days=BILLING_WINDOW_DAYS) if milestones else None
    data["bwc_date"] = bwc_date.isoformat() if bwc_date else ""

    # BWC = status of the billing window
    if not bwc_date:
        data["bwc"] = ""
    else:
        days_left = (bwc_date - today).days
        if days_left < 0:
            data["bwc"] = "Closed"
        elif days_left <= BWC_WARNING_DAYS:
            data["bwc"] = f"Closing soon ({days_left}d)"
        else:
            data["bwc"] = "Open"

    # Region / Country Abbreviation / Country from the destination lookup table
    dest = (data.get("destination_country") or "").strip().upper()
    match = destination_lookup.get(dest, {})
    data["region"] = match.get("region", "")
    data["country_abbreviation"] = match.get("country_abbreviation", "")
    data["country"] = match.get("country", "")
    # Country Code follows the destination's abbreviation
    data["country_code"] = data["country_abbreviation"]
    return data


def _safe(value):
    try:
        return parse_date(value)
    except ValueError:
        return None
