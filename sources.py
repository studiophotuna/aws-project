"""Import from the team's source files: Tango landing page, Coupa report and Billing CT report.

Order of work for one upload (each file is optional, at least one is needed):
  1. Tango landing page (main)  - one task per STT. New STT -> new task; STT already in the tool ->
                                  only its empty Tango columns are filled (the first entered task is kept).
  2. Coupa report (main)        - billing outcome. Matched to a task by GBS Invoice Number, or by HAWB
                                  (Bill of Lading starts with the HAWB). Coupa columns are updated.
  3. Billing CT report (extra)  - only fills columns that are still empty. Matched by STT, then HAWB.
                                  Never creates tasks and never overwrites.

Column headers are matched by name (case, spaces and line breaks ignored), so the columns may be in
any order. Change the mappings below when a report's headers change.
"""
import csv
import io
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter, OrderedDict
from datetime import date, datetime

from openpyxl import load_workbook

from fields import is_blank_marker


def norm(s):
    return " ".join(str(s or "").replace("\n", " ").split()).lower()


def key_of(v):
    """Value used for matching (STT, HAWB, invoice numbers): trimmed, upper case."""
    return cell_text(v).upper()


def cell_text(v):
    if v is None or is_blank_marker(v):
        return ""
    if isinstance(v, datetime):
        v = v.date()
    if isinstance(v, date):
        return v.strftime("%d/%m/%Y")
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


# ---- header -> tool column (header text as in each report, normalised with norm())

TANGO_MAP = {
    "stt": "stt", "hawb": "hawb", "asset id - cnu": "asset_id_cnu", "asset id (cnu)": "asset_id_cnu",
    "project id": "project_id", "origin country": "origin_country", "destination country": "destination_country",
    "lane id (ctn)": "lane_id", "lane id": "lane_id", "mode": "mode", "tango module": "tango_module",
    "file type (over / standard)": "file_type", "file type": "file_type", "cid": "cid",
    "xre": "xre", "pup": "pup",
}

# Coupa columns that the Coupa report owns (updated on every upload)
COUPA_UPDATE = {
    "invoice #": "gbs_invoice_number",
    "status": "coupa_status",
    "dispute reason": "billing_rejection_reason",
    "invoice date": "gbs_inv_date",
    "total": "amount_billed_to_aws",
    "comments": "coupa_comments",           # own column at the end of the tracker
}
# Coupa columns that only fill an empty column (people may have typed their own)
COUPA_FILL = {
    "pick up date": "pup",
}

# Coupa - Payee Central report ("SG Payee Central Remit Details"): AWS Payment Month from "Cash Month"
# (written as 202701, saved as the month number 1), matched on Invoice #. Every row is used, whatever its
# Invoice Status (Paid, Scheduled for payment, ...).
PAYEE_MAP = {"cash month": "aws_payment_month"}

BILLING_CT_FILL = {
    "country-doc#": "supplier_voucher",
    "country-ref#": "country_ref", "invoice currency": "invoice_currency",
    "billing status group drop down": "billing_status_group", "billing status detail drop down": "billing_status",
    "billing rejection reason": "billing_rejection_reason", "gbs invoice number": "gbs_invoice_number",
    "gbs comments": "gbs_comment", "coupa status drop down": "coupa_status",
    "stt": "stt", "hawb/hbl": "hawb",
    "last pod": "last_pod_atd", "ath": "last_ath", "spc": "last_spc", "riw": "last_riw",
    "billing windonw close date forumla": "bwc_date", "billing window close date formula": "bwc_date",
    "cid": "cid", "country invoicing date": "country_invoicing_date",
    "invoicing partner name": "invoicing_partner_name", "invoicing partner id": "invoicing_partner_id",
    "sg ct debtor code": "sg_ct_debtor_code", "sg ct debtor name": "sg_ct_debtor_name",
    "document number": "document_number", "document date": "document_date",
    "posting month drop down": "posting_month", "posting year": "posting_year",
    "amount billed by country": "amount_billed_by_country", "amount billed to aws": "amount_billed_to_aws",
}
# Not read from Billing CT for now: its columns "Inv. TANGO Partner ID" to "Mode" are shifted by one
# (e.g. "PUP" holds the origin), and Region / Country come from the Destination lookup in the tool.
BILLING_CT_SKIPPED = ["Inv. TANGO Partner ID", "Asset ID (CNU)", "XRE", "Project ID", "PUP",
                      "Origin Country", "Destination Country", "Lane ID (CTN)", "Mode", "Region",
                      "Country Abbreviation", "Country", "SG CT Invoicing Date"]

SOURCES = OrderedDict([
    ("tango", {"label": "Tango landing page", "role": "Main source: creates the tasks",
               "needs": ["stt", "hawb"], "map": TANGO_MAP}),
    ("coupa", {"label": "Coupa report", "role": "Main source: Coupa status, invoice and dispute details",
               "needs": ["invoice #", "bill of lading", "status"], "map": {**COUPA_UPDATE, **COUPA_FILL}}),
    ("payee_central", {"label": "Coupa - Payee Central report", "role": "Optional: AWS Payment Month, matched on GBS Invoice Number",
                       "needs": ["invoice #", "cash month"], "map": PAYEE_MAP}),
    ("billing_ct", {"label": "Billing CT report", "role": "Optional: fills columns that are still empty",
                    "needs": ["stt", "hawb/hbl"], "map": BILLING_CT_FILL}),
])


def coupa_status(value, options):
    """Coupa 'Approved' -> 'Billed - Approved' (the tool's Coupa Status values)."""
    v = cell_text(value)
    if not v:
        return ""
    for o in options:
        if norm(o) in (norm(v), norm("Billed - " + v)):
            return o
    return v  # unknown: set_fields reports it and leaves the column as it was


MONTH_NAMES = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def month_number(value):
    """Coupa Inv Month -> month number as text: a date (11/10/2026), 'Oct', 'October', '10' or '2026-10' -> '10'."""
    if isinstance(value, (datetime, date)):
        return str(value.month)
    v = cell_text(value).lower()
    if not v:
        return ""
    if v[:3] in MONTH_NAMES and v[:3].isalpha():
        return str(MONTH_NAMES.index(v[:3]) + 1)
    if v.isdigit() and 1 <= int(v) <= 12:
        return str(int(v))
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})(?:[-/.]\d{1,2}(?:[ T].*)?)?|(\d{1,2})[-/.](\d{4})|\d{1,2}[-/.](\d{1,2})[-/.]\d{4}|20\d\d(\d\d)", v)
    if m:
        n = int(next(g for g in (m.group(2), m.group(3), m.group(5), m.group(6)) if g))
        if 1 <= n <= 12:
            return str(n)
    return v  # not understood: the import lists it as a skipped value


def hkey(s):
    """Header name for matching: no case, spaces or punctuation, so "Invoice#" = "Invoice #" = "INVOICE #"."""
    return re.sub(r"[^a-z0-9]", "", cell_text(s).lower())


HEADER_ROWS = 30  # the header row is looked for in the first 30 rows of every sheet


EXCEL_TYPES = (".xlsx", ".xlsm", ".xls", ".xlsb")
PROTECTED = ("the file is protected (a password or a company sensitivity label such as 'Confidential' encrypts it). "
             "Open it in Excel, choose File > Save As, save a copy as .xlsx without the protection or label, and import that copy")


class Sheets(list):
    """[(sheet name, [(row number, cells)])] plus notes about sheets that were empty in the saved file."""
    notes = None


CONNECTED = ("its data comes from a data connection (Coupa / Power Query) that refreshes when Excel opens the file, "
             "and Excel did not save the rows in the file")


def _tag(el):
    return el.tag.rsplit("}", 1)[-1]


def _pivot_value(el):
    t, v = _tag(el), el.get("v")
    if t == "n":
        f = float(v)
        return int(f) if f.is_integer() else f
    if t == "d":
        try:
            return datetime.fromisoformat(v[:19])
        except (TypeError, ValueError):
            return v
    if t == "b":
        return v in ("1", "true")
    if t == "m":
        return None
    return v  # s (text) and e (error)


def saved_pivot_data(data):
    """Rows that pivot tables keep inside an .xlsx ('Save source data with file', on by default).
    When a report sheet is saved empty (rows refreshed from a connection), its pivot still has them."""
    out = []
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return out
    names = set(z.namelist())
    for d in sorted(n for n in names if re.fullmatch(r"xl/pivotCache/pivotCacheDefinition\d+\.xml", n)):
        root = ET.fromstring(z.read(d))
        rid = root.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        src = next((e for e in root.iter() if _tag(e) == "worksheetSource"), None)
        label = (src.get("sheet") or src.get("name")) if src is not None else None
        fields = []  # (name, shared items) of fields stored in the records
        for cf in (e for e in root.iter() if _tag(e) == "cacheField"):
            if cf.get("databaseField") == "0" or cf.get("formula"):
                continue
            shared = next((e for e in cf if _tag(e) == "sharedItems"), None)
            fields.append((cf.get("name") or "", [_pivot_value(i) for i in shared] if shared is not None else []))
        rels = posixpath.join("xl/pivotCache/_rels", posixpath.basename(d) + ".rels")
        target = None
        if rid and rels in names:
            for r in ET.fromstring(z.read(rels)):
                if r.get("Id") == rid:
                    target = posixpath.normpath(posixpath.join("xl/pivotCache", r.get("Target", "")))
        if not target or target not in names or not fields:
            continue
        rows = [(1, [f for f, _ in fields])]
        n = 1
        for _, el in ET.iterparse(z.open(target)):
            if _tag(el) != "r":
                continue
            cells = []
            for i, c in enumerate(el):
                if _tag(c) == "x":
                    items = fields[i][1] if i < len(fields) else []
                    k = int(c.get("v", -1))
                    cells.append(items[k] if 0 <= k < len(items) else None)
                else:
                    cells.append(_pivot_value(c))
            el.clear()
            n += 1
            if any(c not in (None, "") for c in cells):
                rows.append((n, cells))
        out.append((f"{label or 'pivot'} (data saved with the pivot table)", rows))
    return out


def connected_sheets(data):
    """Names of sheets whose rows come from a data connection (query table), for the 'empty sheet' note."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return set()
    names = set(z.namelist())
    if not any(n.startswith("xl/queryTables/") or n == "xl/connections.xml" for n in names):
        return set()
    R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    wrels = {r.get("Id"): r.get("Target", "") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    out = set()
    for sh in (e for e in wb.iter() if _tag(e) == "sheet"):
        t = wrels.get(sh.get(R), "")
        path = posixpath.normpath(t.lstrip("/") if t.startswith("/") else posixpath.join("xl", t))
        rels = posixpath.join(posixpath.dirname(path), "_rels", posixpath.basename(path) + ".rels")
        if rels not in names:
            continue
        for r in ET.fromstring(z.read(rels)):
            if r.get("Target", "").endswith(".xml") and "queryTable" in r.get("Type", "") + r.get("Target", ""):
                out.add(sh.get("name"))
            elif "/table" in r.get("Type", ""):
                tp = posixpath.normpath(posixpath.join(posixpath.dirname(path), r.get("Target", "")))
                if tp in names and _tag(ET.fromstring(z.read(tp))) == "table" and \
                        ET.fromstring(z.read(tp)).get("tableType") == "queryTable":
                    out.add(sh.get("name"))
    return out


def with_saved_data(sheets, data, name):
    """Add pivot-saved rows when a sheet came back empty, and note sheets that are empty because of a connection."""
    sheets = Sheets(sheets)
    sheets.notes = {}
    if name.endswith((".xlsx", ".xlsm")) and any(not rows for _, rows in sheets):
        try:
            for sn in connected_sheets(data):
                sheets.notes[sn] = CONNECTED
            sheets.extend(saved_pivot_data(data))
        except (KeyError, ET.ParseError, ValueError, zipfile.BadZipFile):
            pass
    return sheets


def read_sheets(stream, filename):
    """Every sheet of an Excel file (or the CSV) as [(sheet name, [(row number, cells)])], read once.
    .xlsx/.xlsm/.xls/.xlsb are read with python-calamine (fast); openpyxl is the fallback for .xlsx/.xlsm."""
    name = (filename or "").lower()
    if name.endswith(".csv"):
        rows = csv.reader(io.StringIO(stream.read().decode("utf-8-sig")))
        return [("CSV", [(n, r) for n, r in enumerate(rows, start=1) if any(c.strip() for c in r)])]
    if not name.endswith(EXCEL_TYPES):
        raise ValueError("use an Excel (.xlsx, .xls, .xlsb) or CSV file")
    data = stream.read()
    # .xlsx/.xlsb are zip files; one that starts like an old .xls container is an encrypted (protected) workbook
    if name.endswith((".xlsx", ".xlsm", ".xlsb")) and data[:4] == b"\xd0\xcf\x11\xe0":
        raise ValueError(PROTECTED)
    try:
        from python_calamine import CalamineWorkbook
    except ImportError:
        CalamineWorkbook = None
    if CalamineWorkbook is not None:
        try:
            wb = CalamineWorkbook.from_filelike(io.BytesIO(data))
            return with_saved_data([(sn, [(n, r) for n, r in enumerate(wb.get_sheet_by_name(sn).to_python(skip_empty_area=False), start=1)
                          if any(c not in (None, "") for c in r)]) for sn in wb.sheet_names], data, name)
        except Exception as e:  # noqa: BLE001
            if re.search(r"password|encrypt|protect", str(e), re.I):
                raise ValueError(PROTECTED) from e
            if not name.endswith((".xlsx", ".xlsm")):
                raise ValueError(f"the file could not be read ({e})") from e
    elif not name.endswith((".xlsx", ".xlsm")):
        raise ValueError("old Excel formats (.xls, .xlsb) need python-calamine: run  pip install -r requirements.txt")
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        out = []
        for ws in wb.worksheets:
            ws.reset_dimensions()  # some exports store a wrong size (e.g. "A1"); read every row and column anyway
            out.append((ws.title, [(n, r) for n, r in enumerate(ws.iter_rows(values_only=True), start=1)
                                   if any(c not in (None, "") for c in r)]))
        return with_saved_data(out, data, name)
    finally:
        wb.close()


def seen(sheets):
    """Short description of what was read, for the 'columns not found' message."""
    parts = []
    for name, rows in sheets:
        first = rows[0] if rows else None
        start = " | ".join([cell_text(c) for c in first[1] if cell_text(c)][:6]) if first else ""
        note = (getattr(sheets, "notes", None) or {}).get(name)
        parts.append(f'"{name}": {len(rows)} row(s)' + (f", row {first[0]} starts: {start or '(empty)'}" if first else "")
                     + (f" ({note}; open it in Excel, let it refresh, copy the sheet and Paste Values into a new"
                        f" workbook, save that as .xlsx and import it)" if note and not rows else ""))
    return "; ".join(parts) or "no sheets with data"


# Other names for the built-in columns, set on the Import > Column names page (loaded before each import):
# {kind: {header key of the name in the file: header key of the built-in name}}
HEADER_ALIASES = {}


def set_aliases(rows):
    """rows: [(source, built-in name, name in file)]."""
    HEADER_ALIASES.clear()
    for kind, canonical, alias in rows:
        if hkey(alias):
            HEADER_ALIASES.setdefault(kind, {})[hkey(alias)] = hkey(canonical)


COL_ACRONYMS = set("SG AWS STT HAWB HBL CNU ID CTN CID XRE PUP FUP CT GBS POD ATH SPC RIW BWC SBI".split())


def nice_name(name):
    """'asset id - cnu' -> 'Asset ID - CNU' (built-in names are stored in lower case)."""
    def word(m):
        w, i = m.group(0), m.start()
        if w.upper() in COL_ACRONYMS:
            return w.upper()
        if i and w.lower() in ("of", "by", "to", "and", "or"):
            return w
        return w[:1].upper() + w[1:] if i == 0 or name[i - 1] in " (/-" else w
    return re.sub(r"[A-Za-z]+", word, name)


def column_list(kind):
    """[(built-in name, tool field or None, needed to recognise the file, other built-in names)] for the
    Column names page: one row per tool field (columns only used for matching get their own row)."""
    src, rows, by_field = SOURCES[kind], [], {}
    for h in list(src["needs"]) + list(src["map"]):
        field = src["map"].get(h)
        row = by_field.get(field) if field else next((r for r in rows if hkey(r[0]) == hkey(h)), None)
        if row is None:
            row = [h, field, False, []]
            rows.append(row)
            if field:
                by_field[field] = row
        elif hkey(h) != hkey(row[0]) and h not in row[3]:
            row[3].append(h)
        row[2] = row[2] or h in src["needs"]
    return [tuple(r) for r in rows]


def _kind_of(needs):
    return next((k for k, v in SOURCES.items() if list(v["needs"]) == list(needs)), None)


def find_header(sheets, needs):
    """(sheet index, row index, header keys) of the first row that has all the report's key columns.
    Header names set on the Column names page are read as the built-in name."""
    want = [hkey(n) for n in needs]
    aliases = HEADER_ALIASES.get(_kind_of(needs), {})
    for si, (_, rows) in enumerate(sheets):
        for i, (_, cells) in enumerate(rows[:HEADER_ROWS]):
            heads = [aliases.get(hkey(h), hkey(h)) for h in cells]
            if all(w in heads for w in want):
                return si, i, heads
    return None


def detect(sheets):
    """Which report this is, from its header row: 'coupa', 'billing_ct', 'tango' or None."""
    return next((k for k in ("coupa", "payee_central", "billing_ct", "tango") if find_header(sheets, SOURCES[k]["needs"])), None)


def used_columns(kind):
    """Header keys the import reads for this report (key columns + mapped columns); others are dropped early,
    so a large report (e.g. 360,000 Coupa rows x 46 columns) stays quick and small."""
    src = SOURCES[kind]
    return {hkey(h) for h in list(src["needs"]) + list(src["map"])}


def header_keys(sheets, kind):
    """Header keys of the report's header row (built-in names after Column names), or []."""
    found = find_header(sheets, SOURCES[kind]["needs"])
    return sorted({h for h in found[2] if h}) if found else []


def missing_columns(heads, kind, previous):
    """Columns the import uses that the previous file of this report had and this file does not
    (the report template changed), one label per tool field. No warning on the first import."""
    heads, previous = set(heads), set(previous or [])
    out = []
    for name, field, _, others in column_list(kind):
        keys = {hkey(n) for n in [name] + list(others)}
        if keys & previous and not keys & heads:
            out.append(nice_name(name))
    return out


def to_rows(sheets, needs, keep=None):
    """Data rows under the header as {header key: value, "_row": row number}. keep: header keys to keep."""
    found = find_header(sheets, needs)
    if not found:
        raise ValueError("the columns " + ", ".join(f"'{n}'" for n in needs) + f" were not found in the first "
                         f"{HEADER_ROWS} rows of any sheet (spaces, capitals and punctuation are ignored). "
                         f"What the import saw: {seen(sheets)}")
    si, i, heads = found
    if keep is not None:
        heads = [h if h in keep else "" for h in heads]
    out = []
    for rn, cells in sheets[si][1][i + 1:]:
        d = {"_row": rn}
        for h, v in zip(heads, cells):
            if h and h not in d:  # first column wins when a header repeats
                d[h] = None if is_blank_marker(v) else v  # "#N/A" from Excel = empty cell
        out.append(d)
    return out


def read_rows(stream, filename, needs):
    return to_rows(read_sheets(stream, filename), needs)


class Report:
    def __init__(self, kind):
        self.kind, self.label = kind, SOURCES[kind]["label"]
        self.rows = self.created = self.updated = self.unchanged = 0
        self.notes = []            # (row, text) - rows left out and why
        self.warnings = Counter()  # "Field: problem" -> count

    def note(self, row, text):
        self.notes.append((row, text))


def run_import(files, user, helpers):
    """files: {kind: rows}. helpers: functions from app.py. Changes the session; the caller commits
    (Apply) or rolls back (Preview). Returns (reports, changes)."""
    Task, db, set_fields = helpers["Task"], helpers["db"], helpers["set_fields"]
    options = helpers["coupa_options"]
    tasks = Task.query.order_by(Task.id).all()
    by_stt, by_hawb, by_inv = {}, {}, {}

    def index(t):
        d = t.data or {}
        for idx, k in ((by_stt, "stt"), (by_hawb, "hawb"), (by_inv, "gbs_invoice_number")):
            if key_of(d.get(k)):
                idx.setdefault(key_of(d[k]), t)  # first entered wins

    for t in tasks:
        index(t)
    before = {t.id: dict(t.data or {}) for t in tasks}
    new_ids = set()
    reports = []

    def save(task, values, rep, row_no):
        """Store values; True when the task really changed."""
        old = dict(task.data or {})
        warns = []
        errs = set_fields(task, values, user, stamp=True, warnings=warns)
        for w in warns:
            rep.warnings[w] += 1
        if errs:
            rep.note(row_no, "; ".join(errs))
            return False
        new = task.data or {}
        if all((old.get(k) or "") == (new.get(k) or "") for k in set(old) | set(new) if k != "updated_as_of"):
            task.data = {**new, "updated_as_of": old.get("updated_as_of", "")}  # nothing new: keep the old stamp
            return False
        return True

    def count(rep, changed):
        if changed:
            rep.updated += 1
        else:
            rep.unchanged += 1

    def fill_blanks(task, values):
        d = task.data or {}
        return {k: v for k, v in values.items() if v not in ("", None) and not str(d.get(k) or "").strip()}

    def mapped(row, mapping):
        out = {}
        for h, key in mapping.items():
            if hkey(h) in row and key not in out:
                v = cell_text(row[hkey(h)])
                if v:
                    out[key] = v
        return out

    # 1. Tango landing page
    if "tango" in files:
        rep = Report("tango")
        seen_in_file = set()
        for row in files["tango"]:
            n = row["_row"]
            rep.rows += 1
            values = mapped(row, TANGO_MAP)
            stt = key_of(values.get("stt"))
            if not stt:
                rep.note(n, "no STT - left out (STT is the identifier)")
                continue
            if stt in seen_in_file:
                rep.note(n, f"STT {values['stt']} appears earlier in this file - left out")
                continue
            seen_in_file.add(stt)
            task = by_stt.get(stt)
            if task is None:
                task = Task(data={}, status="Unassigned")
                db.session.add(task)
                db.session.flush()
                new_ids.add(task.id)
                save(task, values, rep, n)
                rep.created += 1
                index(task)
                continue
            count(rep, save(task, fill_blanks(task, values), rep, n))
        reports.append(rep)

    # 2. Coupa report
    if "coupa" in files:
        rep = Report("coupa")
        not_found, examples = 0, []
        for row in files["coupa"]:
            n = row["_row"]
            rep.rows += 1
            inv, bol = cell_text(row.get(hkey("invoice #"))), cell_text(row.get(hkey("bill of lading")))
            task = by_inv.get(key_of(inv))
            if task is None:
                for cand in (bol, bol.split("-")[0]):
                    if key_of(cand) in by_hawb:
                        task = by_hawb[key_of(cand)]
                        break
                if task is not None:
                    have = cell_text((task.data or {}).get("gbs_invoice_number"))
                    if have and key_of(have) != key_of(inv):
                        rep.note(n, f"invoice {inv}: HAWB {task.data.get('hawb')} (task #{task.id}) already has "
                                    f"invoice {have} - left out, update that task by hand if this one replaces it")
                        continue
            if task is None:  # a PROD export holds every invoice; most are for shipments not in the tool
                not_found += 1
                if len(examples) < 20:
                    examples.append(f"{inv or '(no invoice)'} / {bol or '(no Bill of Lading)'}")
                continue
            update = mapped(row, COUPA_UPDATE)
            if "coupa_status" in update:
                update["coupa_status"] = coupa_status(update["coupa_status"], options)
            values = {**fill_blanks(task, mapped(row, COUPA_FILL)), **update}
            count(rep, save(task, values, rep, n))
            index(task)
        if not_found:
            rep.note(None, f"{not_found} row(s) are for invoices / HAWBs that are not in the tool - not used (Coupa only "
                           f"updates existing tasks). First ones: {', '.join(examples)}{', …' if not_found > len(examples) else ''}")
        reports.append(rep)

    # 3. Coupa - Payee Central report (optional): AWS Payment Month, matched on GBS Invoice Number
    if "payee_central" in files:
        rep = Report("payee_central")
        not_found = 0
        for row in files["payee_central"]:
            n = row["_row"]
            rep.rows += 1
            task = by_inv.get(key_of(cell_text(row.get(hkey("invoice #")))))
            if task is None:
                not_found += 1
                continue
            month = month_number(row.get(hkey("cash month")))
            if not month:
                rep.note(n, f"invoice {cell_text(row.get(hkey('invoice #')))}: no Cash Month - left out")
                continue
            count(rep, save(task, {"aws_payment_month": month}, rep, n))
        if not_found:
            rep.note(None, f"{not_found} row(s) are for invoices that are not in the tool - not used")
        reports.append(rep)

    # 4. Billing CT report (optional, fill empty columns only)
    if "billing_ct" in files:
        rep = Report("billing_ct")
        not_found = 0
        for row in files["billing_ct"]:
            n = row["_row"]
            rep.rows += 1
            values = mapped(row, BILLING_CT_FILL)
            task = by_stt.get(key_of(values.get("stt"))) or by_hawb.get(key_of(values.get("hawb")))
            if task is None:
                not_found += 1
                continue
            if "coupa_status" in values:
                values["coupa_status"] = coupa_status(values["coupa_status"], options)
            values.pop("stt", None)
            count(rep, save(task, fill_blanks(task, values), rep, n))
        if not_found:
            rep.note(None, f"{not_found} row(s) have an STT/HAWB that is not in the tool - not used "
                           "(Billing CT only adds to existing tasks)")
        reports.append(rep)

    # What changed, for the preview
    db.session.flush()
    changes = []
    for t in Task.query.order_by(Task.id).all():
        if t.id in new_ids:
            continue
        old = before.get(t.id, {})
        for k, v in (t.data or {}).items():
            if k not in ("updated_as_of", "pic", "week", "bwc", "bwc_basis", "country_code", "region", "country",
                         "country_abbreviation", "origin_region", "origin_country_abbreviation",
                         "origin_country_name") and (old.get(k) or "") != (v or ""):
                changes.append((t, k, old.get(k) or "", v or ""))
    for rep in reports:  # report template changed: say which expected columns were not in the file
        for label in files.get("_missing", {}).get(rep.kind, []):
            rep.note(None, f"Column '{label}' is not in this file, so it was not imported. If the report renamed it, "
                           f"add the new name on Import > Column names.")
        for header, label in files.get("_auto", {}).get(rep.kind, []):
            rep.note(None, f"Column '{header}' was read as '{label}' (similar name). If that is not right, "
                           f"set the name on Import > Column names.")
        absent = files.get("_absent", {}).get(rep.kind, [])
        if absent:
            rep.note(None, "Not in this file, so left empty: " + ", ".join(absent) + ".")
    return reports, changes, sorted(new_ids)


# --- Match columns: when a report's key columns are not found (a new template), the user picks them -------------
def header_candidates(sheets, limit=6):
    """Likely header rows, best first: [(sheet index, row index, sheet name, row number, [header texts])].
    One per sheet: the row in the first 30 with the most text cells (numbers and dates are data, not headers)."""
    out = []
    for si, (name, rows) in enumerate(sheets):
        best = None
        for ri, (rn, cells) in enumerate(rows[:HEADER_ROWS]):
            texts = [c for c in cells if isinstance(c, str) and c.strip() and not re.fullmatch(r"[\d\s.,/:-]+", c)]
            score = len(texts) - 0.5 * sum(1 for c in cells if isinstance(c, (int, float, date, datetime)))
            if texts and (best is None or score > best[0]):
                best = (score, ri, rn, [cell_text(c).replace("\n", " ").strip() for c in cells])
        if best:
            out.append((best[0], si, best[1], name, best[2], best[3]))
    out.sort(key=lambda x: -x[0])
    return [x[1:] for x in out[:limit]]


def exact_columns(kind, headers):
    """Built-in column names found in these headers under their own name or a saved other name."""
    aliases = HEADER_ALIASES.get(kind, {})
    keys = {aliases.get(hkey(h), hkey(h)) for h in headers if hkey(h)}
    return {name for name, _, _, others in column_list(kind) if {hkey(n) for n in [name] + list(others)} & keys}


def ask_columns(kind, headers):
    """Columns to ask about on the Match columns step: every column the import uses that is not in the file
    under a known name. Empty means the import can go straight to the preview."""
    found = exact_columns(kind, headers)
    return [name for name, _, _, _ in column_list(kind) if name not in found]


def header_rows(sheets, kind):
    """Header row choices for the Match columns step, the row with the report's key columns first."""
    cands = header_candidates(sheets)
    found = find_header(sheets, SOURCES[kind]["needs"])
    if found:
        si, i, _ = found
        cands = [c for c in cands if (c[0], c[1]) != (si, i)]
        cands.insert(0, (si, i, sheets[si][0], sheets[si][1][i][0],
                         [cell_text(c).replace("\n", " ").strip() for c in sheets[si][1][i][1]]))
    return cands


def auto_columns(sheets, kind):
    """Columns the import uses that are not in the file under their own (or a saved other) name, but a header
    has a clearly similar name ("Origin" -> Origin Country): ({file header key: built-in key}, [(header, label)]).
    Used for this import only; the Column names page makes it permanent."""
    found = find_header(sheets, SOURCES[kind]["needs"])
    if not found:
        return {}, []
    si, i, keys = found
    raw = [cell_text(c) for c in sheets[si][1][i][1]]
    known = used_columns(kind)
    guess = guess_columns(kind, raw, min_score=0.8)
    amap, notes = {}, []
    for name, _, _, others in column_list(kind):
        idx = guess.get(name)
        names = {hkey(n) for n in [name] + list(others)}
        if idx is None or idx >= len(keys) or keys[idx] in names or keys[idx] in known or not hkey(raw[idx]):
            continue
        amap[hkey(raw[idx])] = hkey(name)
        notes.append((raw[idx], nice_name(name)))
    return amap, notes


def absent_columns(heads, kind):
    """Labels of the columns the import uses that are not in this file (after other names)."""
    heads = set(heads)
    return [nice_name(name) for name, _, need, others in column_list(kind)
            if not need and not ({hkey(n) for n in [name] + list(others)} & heads)]


def guess_columns(kind, headers, min_score=0.75):
    """{built-in name: header index or None}: exact name (or a saved other name) first, then the closest header."""
    from difflib import SequenceMatcher
    aliases = HEADER_ALIASES.get(kind, {})
    keys = [aliases.get(hkey(h), hkey(h)) for h in headers]
    used, out, wanted = set(), {}, column_list(kind)
    for name, _, _, others in wanted:                     # exact matches
        names = {hkey(n) for n in [name] + list(others)}
        out[name] = next((i for i, k in enumerate(keys) if k in names and i not in used), None)
        if out[name] is not None:
            used.add(out[name])
    scored = []
    for name, _, _, others in wanted:                     # then similar names, best pairs first
        if out[name] is not None:
            continue
        for i, k in enumerate(keys):
            if not k or i in used:
                continue
            words = re.findall(r"[a-z0-9]+", str(headers[i]).lower())

            def score(n):
                n = hkey(n)
                if n in words or (len(n) >= 3 and (k.startswith(n) or k.endswith(n))):
                    return 0.9                                   # "Shipment STT" -> STT, "Transport Mode" -> Mode
                if len(k) >= 4 and k in n:
                    return 0.8                                   # "Origin" -> Origin Country
                return SequenceMatcher(None, n, k).ratio()
            s = max(score(n) for n in [name] + list(others))
            if s >= min_score:
                scored.append((s, name, i))
    for s, name, i in sorted(scored, reverse=True):
        if out[name] is None and i not in used:
            out[name] = i
            used.add(i)
    return out
