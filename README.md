# AWS Project

A Python (Flask) web app for allocating AWS billing tasks to PICs and capturing the tracker fields for each task.

## Features
- **Login** with two roles: **Admin** (allocator) and **PIC**. Passwords are hashed; users can change their own password.
- **Task allocation**: admin ticks tasks, picks a PIC and WL Date, and allocates in bulk. Workload summary per PIC on the dashboard.
- **Task data entry**: every tracker column, grouped exactly like the spreadsheet header:

| Group | Filled by |
|---|---|
| Formulated (BWC, Country Code) | calculated |
| Manual update PIC | PIC |
| Workload allocation (PIC, Week, WL Date) | admin (Week calculated) |
| Manual updated PIC handling per task | PIC (*Updated as of* stamped automatically on save) |
| External lookup (Coupa Status, AWS Payment Month) | PIC (drop-downs) |
| Tango source / Tango Retrieval | imported from Tango CSV/Excel, admin can edit |
| Possible formula based on Destination (Region, Country Abbreviation, Country) | calculated from the Destination lookup table |
| Tango Source cannot be downloaded / Manual input only | PIC |

- Dates are entered and shown as **DD/MM/YYYY**.
- **Import** Tango downloads (CSV or .xlsx); headers are matched to column names; optional update of existing tasks by HAWB / Project ID / etc.
- **Export** the filtered list to Excel with the same two-row header layout.
- Change history per task (who changed what, when).

## Run locally
```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```
Open http://localhost:5000 and log in as `admin` / `ChangeMe123!` — **change this password immediately** (or set `ADMIN_USERNAME` / `ADMIN_PASSWORD` before first run).

Environment variables: `SECRET_KEY` (set a fixed value in production), `DATABASE_URL` (default SQLite file), `PORT`.

## Customising
- **Columns / drop-down values**: `fields.py` (single source of truth for forms, tables, import and export).
- **Formulas** (Week, Billing Window Close Date, BWC, Country Code, Region/Country): `formulas.py`. The billing-window rule is a placeholder (`BILLING_WINDOW_DAYS = 60` after the latest of Last POD/ATD, ATH, SPC, RIW) until the real rule is confirmed.

## Tests
```bash
pip install pytest && python -m pytest
```
