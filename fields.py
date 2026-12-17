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
    "external_lookup":  {"label": "External lookup",                              "source": "pic"},
    "tango_source":     {"label": "Tango source",                                 "source": "import"},
    "tango_retrieval":  {"label": "Tango Retrieval",                              "source": "import"},
    "destination":      {"label": "Possible formula based on Destination",        "source": "formula"},
    "origin":           {"label": "Possible formula based on Origin",             "source": "formula"},
    "manual_only":      {"label": "Tango Source cannot be downloaded / Manual input only", "source": "pic"},
}

LEVELS = ["High", "Medium", "Low"]
PRIORITIES = ["Priority Upload"] + LEVELS
MONTH_NUMBERS = [str(m) for m in range(1, 13)]  # Posting Month, as in the tracker (9 = September)
MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]
# Placeholder lists - replace with the real values used by the team.
COUPA_STATUSES = ["Billed - Draft", "Billed - Pending Approval", "Billed - Approved",
                  "Billed - Disputed", "Billed - Abandoned"]
FILE_TYPES = ["Over", "Standard", "Handover", "Consol House"]
MODES = ["Air", "Ocean", "Road", "Courier"]


def F(key, label, group, type="text", options=None, formula=False, pattern=None, hint=None):
    return {"key": key, "label": label, "group": group, "type": type,
            "options": options or [], "formula": formula, "pattern": pattern, "hint": hint}


FIELDS = [
    # Formulated
    F("bwc", "BWC", "formulated", "date", formula=True),  # = Billing Window Close Date
    # Manual update PIC
    F("priority", "Priority", "manual_pic", "select", PRIORITIES),
    F("manual_coupa_submission_date", "Manual Coupa Submission date", "manual_pic", "date"),
    F("pic_manual_creation_upload", "PIC Manual Creation and Upload", "manual_pic"),
    # Formulated
    F("country_code", "Country Code", "formulated", formula=True),
    # Workload allocation
    F("pic", "PIC", "workload", formula=True),          # set through the allocation screen
    F("week", "Week", "workload", formula=True),        # ISO week of WL Date
    F("wl_date", "WL Date", "workload", "date", formula=True),  # set through allocation
    # Manual updated PIC handling per task
    F("gbs_inv_date", "GBS Inv Date", "pic_task", "date"),
    F("updated_as_of", "Updated as of", "pic_task", "date", formula=True),  # stamped on save
    F("supplier_voucher", "Supplier Voucher", "pic_task"),
    F("country_ref", "Country - Ref #", "pic_task"),
    F("invoice_currency", "Invoice Currency", "pic_task"),
    F("risk", "RISK", "pic_task", "select", LEVELS),
    F("billing_status_group", "Billing Status Group", "pic_task"),
    F("billing_status", "Billing Status", "pic_task"),
    F("billing_rejection_reason", "Billing Rejection Reason", "pic_task", "textarea"),
    F("gbs_invoice_number", "GBS Invoice Number", "pic_task"),
    F("gbs_comment", "GBS Comment", "pic_task", "textarea"),
    F("country_comments", "Country Comments (SG E-BILL)", "pic_task", "textarea"),
    F("date_contact_countries", "Date of contact to countries (SG E-BILL)", "pic_task", "date"),
    # External lookup
    F("coupa_status", "Coupa Status Drop Down", "external_lookup", "select", COUPA_STATUSES),
    F("aws_payment_month", "AWS Payment Month", "external_lookup", pattern=r"[1-9]|1[0-2]|20\d\d(0[1-9]|1[0-2])",
      hint="Month number, e.g. 10 for October (from Coupa Inv Month); YYYYMM such as 202611 is also accepted"),
    # Tango source
    F("fup", "FUP", "tango_source"),
    F("stt", "STT", "tango_source"),
    F("hawb", "HAWB", "tango_source"),
    F("asset_id_cnu", "Asset ID - CNU", "tango_source"),
    F("xre", "XRE", "tango_source"),
    F("project_id", "Project ID", "tango_source"),
    F("pup", "PUP", "tango_source", "date"),
    F("origin_country", "Origin country", "tango_source"),
    F("destination_country", "Destination country", "tango_source"),
    F("lane_id", "Lane ID (CTN)", "tango_source"),
    F("mode", "Mode", "tango_source", "select", MODES),
    # Tango Retrieval
    F("tango_module", "Tango Module", "tango_retrieval"),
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
    F("invoicing_partner_name", "Invoicing Partner Name", "manual_only"),
    F("invoicing_partner_id", "Invoicing Partner ID", "manual_only"),
    F("sg_ct_debtor_code", "SG CT Debtor code", "manual_only"),
    F("sg_ct_debtor_name", "SG CT Debtor Name", "manual_only"),
    F("document_number", "Document Number (IP number)", "manual_only"),
    F("reference_document_number", "Reference document number", "manual_only"),
    F("document_date", "Document Date", "manual_only", "date"),
    F("posting_month", "Posting Month Drop down", "manual_only", "select", MONTH_NUMBERS),
    F("posting_year", "Posting Year", "manual_only", "number"),
    F("amount_billed_by_country", "Amount Billed by country", "manual_only", "number"),
    F("amount_billed_to_aws", "Amount Billed to AWS", "manual_only", "number"),
    # Added after the tracker columns: Coupa report "Comments" (shown on the form with Coupa Status)
    F("coupa_comments", "Coupa Comments", "external_lookup", "textarea"),
    # Added after the tracker columns: the Location lookup applied to Origin country
    F("origin_region", "Origin Region", "origin", formula=True),
    F("origin_country_abbreviation", "Origin Country Abbreviation", "origin", formula=True),
    F("origin_country_name", "Origin Country Name", "origin", formula=True),
]

FIELD_BY_KEY = {f["key"]: f for f in FIELDS}
DATE_KEYS = {f["key"] for f in FIELDS if f["type"] == "date"}

# Dates may also be "NA" (not applicable), as in the tracker.
NA_VALUES = {"NA", "N/A", "N.A."}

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


def editable_by(field, role):
    """Can a user with this role type into this field?"""
    if field["formula"]:
        return False
    source = GROUPS[field["group"]]["source"]
    if role in ("admin", "team_lead"):
        return True
    return source == "pic"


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
STEPS = [{"title": t, "hint": h,
          "fields": [f for f in FIELDS if f["group"] in groups]} for t, h, groups in _STEP_DEFS]
STEP_OF = {f["key"]: i for i, s in enumerate(STEPS) for f in s["fields"]}


def readonly_note(field):
    """Short hover note explaining why a field is locked."""
    if field["key"] in ("pic", "wl_date"):
        return "Set on the Allocate page"
    if field["formula"]:
        return "Calculated automatically"
    if GROUPS[field["group"]]["source"] == "import":
        return "Imported from Tango (admin can edit)"
    return "Read only"
