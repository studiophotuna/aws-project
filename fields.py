"""Field definitions for an AWS billing task.

Every column from the tracker is declared here, in the same order as the
spreadsheet. To add, rename or move a field, edit this file only: the forms,
tables and Excel export are all generated from it.

Field attributes
----------------
key      internal name (used in the database JSON and in CSV import headers)
label    column header shown to users / in the Excel export
group    one of the GROUPS keys below (decides who fills it in)
type     text | date | number | select | textarea
options  list of choices for "select" fields
"""

# Who is responsible for each group of columns.
#   source:  pic      -> the PIC assigned to the task fills it in
#            admin    -> the allocator/admin fills it in
#            import   -> loaded from Tango (CSV/Excel upload), admin can edit
#            formula  -> calculated by the app, read-only
GROUPS = {
    "formulated":       {"label": "Formulated",                                   "source": "formula"},
    "manual_pic":       {"label": "Manual update PIC",                            "source": "pic"},
    "workload":         {"label": "Workload allocation",                          "source": "admin"},
    "pic_task":         {"label": "Manual updated PIC handling per task",         "source": "pic"},
    "external_lookup":  {"label": "External lookup",                              "source": "import"},
    "tango_source":     {"label": "Tango source",                                 "source": "import"},
    "tango_retrieval":  {"label": "Tango Retrieval",                              "source": "import"},
    "destination":      {"label": "Possible formula based on Destination",        "source": "formula"},
    "origin":           {"label": "Possible formula based on Origin",             "source": "formula"},
    "manual_only":      {"label": "Tango Source cannot be downloaded / Manual input only", "source": "pic"},
}

LEVELS = ["High", "Medium", "Low"]
# Priority follows the SLA from the POD date (Last POD / ATD): label, alert tag, CSS / Excel colour.
# The day limits are set on Admin > BWC & SLA rules (formulas.SLA_RULE).
SLA_LEVELS = [
    ("On time", "GREEN", "2E7D32"),
    ("Priority", "AMBER", "F0A500"),
    ("High Priority", "RED", "C62828"),
    ("1st Escalation", "WARNING BWC", "D9730D"),
    ("2nd Escalation", "BWC", "8E1B1B"),
    ("3rd Escalation", "BEYOND BWC", "3B0A0A"),
]
PRIORITIES = [label for label, _, _ in SLA_LEVELS]
SLA_ALERT = {label: alert for label, alert, _ in SLA_LEVELS}
SLA_COLOUR = {label: colour for label, _, colour in SLA_LEVELS}
# Billing Rejection Reason: the AWS error codes (stored as the code, shown with the definition)
ERROR_CODES = [
    ("MCNU", "Missing Asset ID(s) in Container Number (CNU) field."),
    ("MCID", "Missing CID Partner ID."),
    ("MWCO", "Missing WCO value. The WCO field contains the Destination Site Code and must be populated."),
    ("MWON", "Missing Work Order Number."),
    ("MCTN", "Missing CTN"),
    ("MSCO", "Missing SCO"),
    ("MCCO", "Missing CCO"),
    ("MVREF", "Missing Various Reference"),
    ("NSGCT", "Non-GBS Invoice, incorrectly billed to SG CT."),
    ("MINV", "Missing Country Invoice"),
    ("IINV", "Invalid Country Invoice"),
    ("HAND", "Handover Shipment"),
    ("MPOD", "Missing delivery date: POD, ATH, or SPC depending on leg."),
    ("ICHG", "Invalid Charge Code / Amount"),
    ("ICID", "Invalid CID Partner ID."),
    ("ICUR", "Invalid Currency, all AWS invoices must be in USD."),
    ("IFUP", "Invalid FUP (structure/content of FUP field does not match expected HAWB)."),
    ("ILPC", "Invalid Lane Pair Combination. The Lane ID and Orig/Dest country pairs do not match."),
    ("ILID", "Invalid or missing Lane ID."),
    ("IPID", "Invalid or missing Project ID."),
    ("MCTS", "Missing CTS value. The CTS field contains the Origin Site Code and must be populated."),
    ("MFUP", "Missing expected FUP (HAWB from main leg)."),
    ("MPUP", "Missing pickup date: PUP, SDV, or DTH depending on leg."),
    ("UCHG", "Unknown Charge Code / Amount"),
    ("VPID-IXRE", "Valid Project ID, invalid XREF; the WWAWSD Project ID is present, however the XREF field is incorrect."),
    ("VPID-MXRE", "Valid Project ID, missing XREF; WWAWSD files require the XREF field to contain the actual Project ID."),
    ("IPID-VXRE", "All delivery leg invoices must have a Project ID of WWAWSD. XREF field is valid in this case."),
    ("IDPC", "Invalid Departure Country. The country code indicated in the \"DepartureCountry\" field is invalid."),
    ("IDTC", "Invalid Destination Country. The country code indicated in the \"DestinationCountry\" field is invalid."),
    ("IICT", "Invalid invoice count. Too many active invoices for the given leg. One or more invoices need to be cancelled."),
    ("IPCS", "Invalid Pieces count to Rack count in \"Container Number (CNU)\" field."),
    ("ISTC", "Invalid Storage Charge Description."),
    ("MPCS", "Missing \"Pieces\" count for Racks shipment."),
    ("MCWT", "Missing Charge Weight for VMI shipment."),
    ("MHAWB", "Missing HAWB."),
]
ERROR_CODE_TEXT = dict(ERROR_CODES)
MONTH_NUMBERS = [str(m) for m in range(1, 13)]  # Posting Month, as in the tracker (9 = September)
MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]
# Placeholder lists - replace with the real values used by the team.
COUPA_STATUSES = ["Billed - Draft", "Billed - Pending Approval", "Billed - Approved",
                  "Billed - Disputed", "Billed - Abandoned", "Billed - Not in Coupa"]
FILE_TYPES = ["Over", "Standard", "Handover", "Consol House", "CTP", "B2B House"]
MODES = ["Air", "Land", "Sea"]
TANGO_MODULES = ["Air Import", "Air Export", "Land Import/Export", "Sea Import", "Sea Export"]
MODULE_MODE = {m: m.split(" ")[0] for m in TANGO_MODULES}  # "Sea Export" -> "Sea": the Mode a module belongs to


def modules_for(mode):
    """Tango Modules that match a Mode (all of them when no Mode is set)."""
    return [m for m in TANGO_MODULES if not mode or MODULE_MODE[m] == mode]
# Other spellings found in reports and old trackers -> the value used in the tool
MODE_ALIASES = {"air": "Air", "air freight": "Air", "airfreight": "Air", "by air": "Air",
                "land": "Land", "road": "Land", "road freight": "Land", "truck": "Land", "trucking": "Land",
                "rail": "Land", "ftl": "Land", "ltl": "Land", "cross border": "Land",
                "sea": "Sea", "ocean": "Sea", "ocean freight": "Sea", "sea freight": "Sea", "seafreight": "Sea",
                "fcl": "Sea", "lcl": "Sea", "by sea": "Sea",
                "courier": "Air", "express": "Air", "air courier": "Air"}


def norm_mode(raw):
    """'Ocean' -> 'Sea', 'Road' -> 'Land'; values already in MODES stay; anything else is returned as given."""
    v = " ".join(str(raw or "").split())
    return MODE_ALIASES.get(v.lower(), v)


def norm_tango_module(raw, mode=""):
    """'AIR EXPORT', 'Ocean import', 'AE', 'Land' -> the TANGO_MODULES value. A bare 'Import' / 'Export'
    uses the Mode (Air + Export -> Air Export). Anything else is returned as given."""
    v = " ".join(str(raw or "").replace("-", " ").replace("_", " ").split()).lower()
    if not v:
        return ""
    short = {"ai": "Air Import", "ae": "Air Export", "si": "Sea Import", "se": "Sea Export",
             "oi": "Sea Import", "oe": "Sea Export", "li": "Land Import/Export", "le": "Land Import/Export"}
    if v in short:
        return short[v]
    words = v.replace("/", " ").split()
    way = "Import" if "import" in words or "imp" in words else "Export" if "export" in words or "exp" in words else ""
    m = next((MODE_ALIASES[w] for w in words if w in MODE_ALIASES), "") or norm_mode(mode)
    if m == "Land" and (way or "land" in words or len(words) == 1):
        return "Land Import/Export"
    if m in ("Air", "Sea") and way:
        return f"{m} {way}"
    return " ".join(str(raw).split())


def F(key, label, group, type="text", options=None, formula=False, pattern=None, hint=None, **extra):
    """extra: required ("always" | "unbilled" | "billed"), auto (filled by the tool or an import, read only on the
    form), source (who fills it, instead of the group's), strict=False (a select that keeps other imported values),
    option_text ({value: text shown})."""
    return {"key": key, "label": label, "group": group, "type": type,
            "options": options or [], "formula": formula, "pattern": pattern, "hint": hint, **extra}


FIELDS = [
    # Formulated
    F("bwc", "BWC", "formulated", "date", formula=True),  # = Billing Window Close Date
    # Manual update PIC
    F("priority", "Priority", "manual_pic", "select", PRIORITIES, formula=True),  # SLA from the POD date
    F("manual_coupa_submission_date", "Manual Coupa Submission date", "manual_pic", "date"),
    F("pic_manual_creation_upload", "PIC Manual Creation and Upload", "manual_pic"),
    # Formulated
    F("country_code", "Country Code", "formulated", formula=True),
    # Workload allocation
    F("pic", "PIC", "workload", formula=True),          # set through the allocation screen
    F("week", "Week", "workload", formula=True),        # ISO week of WL Date
    F("wl_date", "WL Date", "workload", "date", formula=True),  # set through allocation
    # Manual updated PIC handling per task
    F("gbs_inv_date", "GBS Inv Date", "pic_task", "date", auto=True),  # set when the GBS Invoice Number is filled
    F("updated_as_of", "Updated as of", "pic_task", "date", formula=True),  # stamped on save
    F("supplier_voucher", "Supplier Voucher", "pic_task", required="always"),
    F("country_ref", "Country - Ref #", "pic_task", required="always"),
    F("invoice_currency", "Invoice Currency", "pic_task"),
    F("risk", "RISK", "pic_task", "select", ["YES", "NO"], formula=True),  # YES after 70 days from POD
    F("billing_status_group", "Billing Status Group", "pic_task"),
    F("billing_status", "Billing Status", "pic_task", "select", ["Billed", "Unbilled"], formula=True),
    F("billing_rejection_reason", "Billing Rejection Reason", "pic_task", "select", [c for c, _ in ERROR_CODES],
      required="unbilled", strict=False, option_text={c: f"{c} - {t}" for c, t in ERROR_CODES}),
    F("gbs_invoice_number", "GBS Invoice Number", "pic_task"),
    F("gbs_comment", "GBS Comment", "pic_task", "textarea", required="unbilled"),
    F("country_comments", "Country Comments (SG E-BILL)", "pic_task", "textarea"),
    F("date_contact_countries", "Date of contact to countries (SG E-BILL)", "pic_task", "date"),
    # External lookup
    F("coupa_status", "Coupa Status Drop Down", "external_lookup", "select", COUPA_STATUSES),
    F("aws_payment_month", "AWS Payment Month", "external_lookup", pattern=r"[1-9]|1[0-2]|20\d\d(0[1-9]|1[0-2])",
      hint="Month number, e.g. 10 for October (from the Coupa - Payee Central report); YYYYMM such as 202611 is also accepted"),
    # Tango source
    F("fup", "FUP", "tango_source", formula=True),  # same as the HAWB
    F("stt", "STT", "tango_source"),                # the identifier: set when the task is created, then read only
    F("hawb", "HAWB", "tango_source"),
    F("asset_id_cnu", "Asset ID - CNU", "tango_source", required="always"),
    F("xre", "XRE", "tango_source"),
    F("project_id", "Project ID", "tango_source"),
    F("pup", "PUP", "tango_source", "date", required="always"),
    F("origin_country", "Origin country", "tango_source"),
    F("destination_country", "Destination country", "tango_source"),
    F("lane_id", "Lane ID (CTN)", "tango_source", required="always"),
    F("mode", "Mode", "tango_source", "select", MODES),
    # Tango Retrieval
    F("tango_module", "Tango Module", "tango_retrieval", "select", TANGO_MODULES, strict=False),
    F("file_type", "File Type (over / Standard)", "tango_retrieval", "select", FILE_TYPES),
    F("last_pod_atd", "Last POD / ATD (over)", "tango_retrieval", "date"),
    F("last_ath", "Last ATH", "tango_retrieval", "date"),
    F("last_spc", "Last SPC", "tango_retrieval", "date"),
    F("last_riw", "Last RIW", "tango_retrieval", "date"),
    # Extracted from a separate file and imported (match on HAWB / Project ID etc.)
    F("bwc_date", "Billing Window Close Date Formula", "tango_retrieval", "date"),
    F("cid", "CID", "tango_retrieval"),
    # Possible formula based on Destination
    F("region", "Region", "destination", formula=True),
    F("country_abbreviation", "Country Abbreviation", "destination", formula=True),
    F("country", "Country", "destination", formula=True),
    # Tango Source cannot be downloaded / Manual input only
    F("country_invoicing_date", "Country Invoicing Date", "manual_only", "date"),
    F("country_invoicing_date_2", "Country Invoicing Date 2", "manual_only", "date", pair="country_invoicing_date",
      hint="Optional: only when the country used two invoice dates"),
    F("invoicing_partner_name", "Invoicing Partner Name", "manual_only", source="import"),  # from Billing CT
    F("invoicing_partner_id", "Invoicing Partner ID", "manual_only", source="import"),
    F("sg_ct_debtor_code", "SG CT Debtor code", "manual_only"),
    F("sg_ct_debtor_name", "SG CT Debtor Name", "manual_only"),
    F("document_number", "Document Number (IP number)", "manual_only", required="billed"),
    F("reference_document_number", "Reference document number", "manual_only"),
    F("document_date", "Document Date", "manual_only", "date"),
    F("document_date_2", "Document Date 2", "manual_only", "date", pair="document_date",
      hint="Optional: only when there are two document dates"),
    F("posting_month", "Posting Month Drop down", "manual_only", "select", MONTH_NUMBERS),
    F("posting_year", "Posting Year", "manual_only", "number"),
    F("amount_billed_by_country", "Amount Billed by country", "manual_only", "number", required="billed"),
    F("amount_billed_to_aws", "Amount Billed to AWS", "manual_only", "number", required="billed"),
    # Added after the tracker columns: Coupa report "Comments" (shown on the form with Coupa Status)
    F("coupa_comments", "Coupa Comments", "external_lookup", "textarea"),
    # Added after the tracker columns: the Location lookup applied to Origin country
    F("origin_region", "Origin Region", "origin", formula=True),
    F("origin_country_abbreviation", "Origin Country Abbreviation", "origin", formula=True),
    F("origin_country_name", "Origin Country Name", "origin", formula=True),
]

FIELD_BY_KEY = {f["key"]: f for f in FIELDS}
DATE_KEYS = {f["key"] for f in FIELDS if f["type"] == "date"}
# Optional second dates ("Country Invoicing Date 2") are not tracker columns of their own: the Excel / CSV
# output shows them in the first date's column as "Date 1 - Date 2", and an import splits that back.
SHEET_FIELDS = [f for f in FIELDS if not f.get("pair")]
SECOND_DATE = {f["pair"]: f["key"] for f in FIELDS if f.get("pair")}

# Dates may also be "NA" (not applicable), as in the tracker.
NA_VALUES = {"NA", "N/A", "N.A."}
# Excel lookup errors in files ("#N/A") mean "no value": they are ignored by imports and stored as blank.
BLANK_MARKERS = {"#N/A", "#N/A N/A"}


def is_blank_marker(v):
    return isinstance(v, str) and " ".join(v.split()).upper() in BLANK_MARKERS

# ---- Excel output: same layout as the team's tracker (sample "Book33.xlsx") ----
# Header text per column, in tracker order. Date columns carry the DD,MM,YYY note.
SHEET_HEADERS = {
    "wl_date": "WL Date\nDD,MM,YYY", "gbs_inv_date": "GBS Inv Date\nDD,MM,YYY",
    "updated_as_of": "Updated as of :", "country_comments": "Country Comments\n(SG E-BILL)",
    "date_contact_countries": "Date of contact to countries\n(SG E-BILL)", "pup": "PUP\nDD,MM,YYY",
    "file_type": "File Type\n(over / Standard)", "last_pod_atd": "Last POD / ATD (over)\nDD,MM,YYY",
    "last_ath": "Last ATH\nDD,MM,YYY", "last_spc": "Last SPC\nDD,MM,YYY", "last_riw": "Last RIW\nDD,MM,YYY",
    "bwc_date": "Billing Window Close Date Formula\nDD,MM,YYY", "invoicing_partner_name": "Invoicing Partner Name ",
    "invoicing_partner_id": "Invoicing Partner ID ", "document_number": "Document Number\n(IP number)",
}

# Header colours: (fill, font colour) per band, plus yellow-font exceptions.
SHEET_STYLE = {
    "formulated_band": ("CAEDFB", "FF0000"),   # BWC .. Country Code
    "external_band": ("C0E6F5", "000000"),     # Coupa Status, AWS Payment Month
    "main": ("0070C0", "FFFFFF"),
}
SHEET_YELLOW = {"tango_module", "file_type", "region", "country_abbreviation", "country", "document_number",
                "origin_region", "origin_country_abbreviation", "origin_country_name"}
SHEET_WIDTHS = {  # column letter -> width, copied from the sample
    "A": 10.1, "B": 13.3, "C": 8.4, "E": 9.0, "F": 7.3, "G": 6.6, "H": 9.1, "K": 11.0, "L": 9.0, "M": 8.4,
    "N": 6.1, "O": 7.4, "P": 17.6, "Q": 8.7, "R": 11.7, "S": 78.1, "T": 198.4, "U": 8.4, "V": 15.0, "W": 8.9,
    "X": 12.0, "Y": 15.1, "Z": 12.0, "AA": 11.0, "AB": 5.4, "AC": 10.1, "AD": 9.1, "AE": 9.3, "AG": 40.3,
    "AH": 7.1, "AI": 9.3, "AJ": 9.4, "AK": 9.1, "AM": 9.0, "AO": 10.1, "AP": 14.7, "AQ": 8.3, "AR": 9.0,
    "AT": 9.1, "AU": 9.0, "AW": 8.0, "AY": 11.0, "BA": 9.1, "BB": 8.7, "BD": 8.6,
    "BF": 40.0,  # Coupa Comments (added column)
    "BG": 9.0, "BH": 9.0, "BI": 14.0,  # Origin Region / Abbreviation / Country Name (added columns)
}


def sheet_header(field):
    return SHEET_HEADERS.get(field["key"], field["label"])


def sheet_band(field):
    if field["group"] in ("formulated", "manual_pic"):
        return "formulated_band"
    if field["group"] == "external_lookup":
        return "external_band"
    return "main"


# Columns shown in the task list tables (keep short).
LIST_COLUMNS = ["stt", "bwc", "priority", "pic", "week", "wl_date", "hawb", "project_id",
                "gbs_invoice_number", "destination_country", "coupa_status"]


def field_source(field):
    return field.get("source") or GROUPS[field["group"]]["source"]


def editable_by(field, role):
    """Can a user with this role type into this field on the task form?"""
    if field["formula"] or field.get("auto"):
        return False
    if role in ("admin", "team_lead"):
        return True
    return field_source(field) == "pic"


REQUIRED_NOTE = {"always": "Required",
                 "unbilled": "Required while there is no GBS Invoice Number (unbilled)",
                 "billed": "Required once the GBS Invoice Number is filled (billed)"}


def required_now(field, data):
    """Is this field mandatory for a task with these values?"""
    rule = field.get("required")
    billed = bool(str(data.get("gbs_invoice_number") or "").strip())
    return rule == "always" or (rule == "unbilled" and not billed) or (rule == "billed" and billed)


def missing_required(data):
    """Mandatory fields that are empty for this task, in column order."""
    return [f for f in FIELDS if required_now(f, data) and not str(data.get(f["key"]) or "").strip()]


# The task page is a step-by-step flow. Steps follow the tracker's column order:
# step 1 is the first block of columns (BWC .. WL Date), then the PIC clicks Next.
_STEP_DEFS = [
    ("Task details", "Priority and Coupa submission. BWC, PIC and week are filled in automatically.",
     ["formulated", "manual_pic", "workload"]),
    ("GBS billing", "Invoice and billing status handled by the PIC.", ["pic_task"]),
    ("Coupa & payment", "Coupa status, AWS payment month and Coupa comments.", ["external_lookup"]),
    ("Shipment (Tango)", "Shipment data loaded from Tango, for reference.",
     ["tango_source", "tango_retrieval", "destination", "origin"]),
    ("Country invoicing", "Details that cannot be downloaded from Tango.", ["manual_only"]),
]
# Mandatory fields come first in each step (then the others in tracker order).
STEPS = [{"title": t, "hint": h,
          "fields": sorted([f for f in FIELDS if f["group"] in groups], key=lambda f: not f.get("required"))}
         for t, h, groups in _STEP_DEFS]
STEP_OF = {f["key"]: i for i, s in enumerate(STEPS) for f in s["fields"]}


def readonly_note(field):
    """Short hover note explaining why a field is locked."""
    if field["key"] in ("pic", "wl_date"):
        return "Set on the Allocate page"
    if field["key"] == "priority":
        return "Set automatically from the SLA (days since the POD date)"
    if field["key"] == "fup":
        return "Same as the HAWB"
    if field["key"] == "gbs_inv_date":
        return "Filled automatically when the GBS Invoice Number is entered (or from the Coupa report)"
    if field["formula"]:
        return "Calculated automatically"
    if field_source(field) == "import":
        src = {"external_lookup": "the Coupa reports", "manual_only": "the Billing CT report"}.get(field["group"], "Tango")
        return f"Filled from {src} (Admin or Team Lead can edit)"
    return "Read only"
