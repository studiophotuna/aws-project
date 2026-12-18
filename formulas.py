"""Calculated ("Formulated") columns.

The exact business rules were not specified yet, so each formula below is a
clearly-marked assumption that can be changed in one place.
"""
from datetime import date, datetime, timedelta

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


def find_location(value, location_lookup):
    """Region / abbreviation / country for an origin or destination value.
    The team's Location lookup table wins; otherwise the built-in table reads
    airport codes (SIN, NRT...), ISO codes and country names."""
    key = (value or "").strip().upper()
    return (location_lookup.get(key) or place(key)) if key else {}


def apply_formulas(data, location_lookup, today=None):
    """Fill formula fields in `data` (dict of key -> stored value) in place.

    location_lookup: dict keyed by upper-cased location (origin or destination
    as in Tango) with {"region", "country_abbreviation", "country"}.
    """
    today = today or date.today()

    # Week = ISO week number of the WL Date
    wl = _safe(data.get("wl_date"))
    data["week"] = str(wl.isocalendar()[1]) if wl else ""

    # BWC = the Billing Window Close Date (Billing CT report). Without it, BWC is calculated: base date + N days.
    bwc_date = _safe(data.get("bwc_date"))
    if bwc_date:
        data["bwc"], data["bwc_basis"] = bwc_date.isoformat(), "From the Billing Window Close Date (Billing CT)"
    else:
        data["bwc"], data["bwc_basis"] = calculated_bwc(data)

    # Region / Country Abbreviation / Country from the Location lookup, for the destination...
    match = find_location(data.get("destination_country"), location_lookup)
    data["region"] = match.get("region", "")
    data["country_abbreviation"] = match.get("country_abbreviation", "")
    data["country"] = match.get("country", "")
    # Country Code follows the destination's abbreviation
    data["country_code"] = data["country_abbreviation"]
    # FUP is the same as the HAWB; Billing Status follows the GBS Invoice Number
    data["fup"] = data.get("hawb", "") or ""
    data["billing_status"] = "Billed" if str(data.get("gbs_invoice_number") or "").strip() else "Unbilled"
    # Priority and RISK from the SLA: days since the POD date (Last POD / ATD)
    sla = sla_level(data, today)
    data["priority"], data["sla_days"], data["sla_basis"] = sla["label"], sla["days"], sla["basis"]
    data["risk"] = "" if sla["days"] == "" else ("YES" if sla["days"] > SLA_RULE["esc1"] else "NO")
    # ...and the same for the origin
    origin = find_location(data.get("origin_country"), location_lookup)
    data["origin_region"] = origin.get("region", "")
    data["origin_country_abbreviation"] = origin.get("country_abbreviation", "")
    data["origin_country_name"] = origin.get("country", "")
    return data


# Calculated BWC when there is no Billing Window Close Date. Changed on the Admin > BWC rule page.
BWC_BASES = [("last_pod_atd", "Last POD / ATD (over)"), ("last_ath", "Last ATH"), ("last_spc", "Last SPC"),
             ("last_riw", "Last RIW"), ("pup", "PUP"), ("latest", "The latest of these dates")]
BWC_RULE = {"base": "last_pod_atd", "days": 90}


def set_bwc_rule(rule):
    base = (rule or {}).get("base")
    try:
        days = int((rule or {}).get("days"))
    except (TypeError, ValueError):
        days = 90
    BWC_RULE.update(base=base if base in dict(BWC_BASES) else "last_pod_atd", days=max(0, min(days, 3650)))


def calculated_bwc(data):
    """(BWC as ISO date or "", explanation) from the BWC rule."""
    names, days = dict(BWC_BASES), BWC_RULE["days"]
    if BWC_RULE["base"] == "latest":
        dates = [(d, names[k]) for k, _ in BWC_BASES[:-1] if (d := _safe(data.get(k)))]
        if not dates:
            return "", "Not calculated yet: no Last POD / ATD, ATH, SPC, RIW or PUP date"
        base, label = max(dates)
    else:
        base, label = _safe(data.get(BWC_RULE["base"])), names[BWC_RULE["base"]]
        if not base:
            return "", f"Not calculated yet: needs {label} (or the Billing Window Close Date)"
    return (base + timedelta(days=days)).isoformat(), f"Calculated: {label} {fmt_date(base)} + {days} days"


# SLA from the POD date (Last POD / ATD), changed on the Admin > BWC & SLA rules page.
# A level starts when the days since POD are MORE than its number:
#   up to 10 On time (GREEN) · >10 Priority (AMBER) · >14 High Priority (RED, AWS KPI initial submission)
#   >70 1st Escalation (WARNING BWC; RISK = YES) · >80 2nd Escalation (BWC) · >90 3rd Escalation (BEYOND BWC)
# ASSUMPTION: the list gives "more than 70" for the 1st and "up to 90" for the 2nd escalation, so the 2nd starts at
# day 81 by default (the last 10 days before BWC).
SLA_RULE = {"priority": 10, "high": 14, "esc1": 70, "esc2": 80, "esc3": 90}
SLA_STEPS = [("esc3", "3rd Escalation"), ("esc2", "2nd Escalation"), ("esc1", "1st Escalation"),
             ("high", "High Priority"), ("priority", "Priority")]


def set_sla_rule(rule):
    """Keep the day limits whole numbers that go up (priority < high < esc1 < esc2 < esc3)."""
    new, last = {}, -1
    for k in ("priority", "high", "esc1", "esc2", "esc3"):
        try:
            v = int((rule or {}).get(k, SLA_RULE[k]))
        except (TypeError, ValueError):
            v = SLA_RULE[k]
        v = max(last + 1, min(v, 3650))
        new[k] = last = v
    SLA_RULE.update(new)


def sla_level(data, today=None):
    """{"label", "days", "basis"}: days from the POD date to today, or to the GBS Inv Date once billed
    (the SLA stops when the shipment is billed)."""
    pod = _safe(data.get("last_pod_atd"))
    if not pod:
        return {"label": "", "days": "", "basis": "No priority yet: needs the Last POD / ATD date"}
    billed = str(data.get("gbs_invoice_number") or "").strip()
    inv = _safe(data.get("gbs_inv_date")) if billed else None
    end = inv or (today or date.today())
    days = (end - pod).days
    label = next((name for k, name in SLA_STEPS if days > SLA_RULE[k]), "On time")
    until = f"GBS Inv Date {fmt_date(inv)} (billed)" if inv else "today"
    return {"label": label, "days": days, "basis": f"{days} days from POD {fmt_date(pod)} to {until}"}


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
