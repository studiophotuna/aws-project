# AWS Project

A Python (Flask) web app for allocating AWS billing tasks to PICs and capturing the tracker fields for each task.

## Features
- **Login** with four roles (permissions live in `ROLES` in `models.py`). Passwords are hashed; users can change their own password.

| | Admin | Team Lead | Specialist | Associate |
|---|---|---|---|---|
| Work on own tasks, download own reports | ✓ | ✓ | ✓ | ✓ |
| Allocate tasks to Associates (unassigned tasks and tasks held by Associates) | ✓ | ✓ | ✓ | |
| See all tasks, allocate, create/import tasks, edit Tango columns | ✓ | ✓ | | |
| Manage users and location lookup, delete tasks | ✓ | | | |

- **Task allocation (random first)**: the Allocate page shares the unassigned tasks (or only the ticked ones) out at
  random, evenly, between the people picked. Everyone **online** (active in the last 15 minutes; open pages keep you
  online, logging out takes you offline) is picked to start with, except yourself and the Admin account; offline people
  can't be picked. **Manual assignment** (ticked tasks to one PIC, or unassign) is folded below as the secondary option.
  Workload summary per PIC on the dashboard.
- **Task data entry**: every tracker column, grouped exactly like the spreadsheet header:

| Group | Filled by |
|---|---|
| Formulated (BWC, Country Code) | calculated — BWC = the Billing Window Close Date (red when closed, orange when closing within 7 days); Country Code from the Location lookup (destination) |
| Manual update PIC | PIC |
| Workload allocation (PIC, Week, WL Date) | admin (Week calculated) |
| Manual updated PIC handling per task | PIC (*Updated as of* stamped automatically on save) |
| External lookup (Coupa Status, Coupa Comments, AWS Payment Month) | Coupa report / Coupa - Payee Central report (Admin or Team Lead can edit) |
| Tango source / Tango Retrieval | imported from Tango CSV/Excel, admin can edit |
| Billing Window Close Date | imported from its separate file (Import → match on HAWB/Project ID to update existing tasks) |
| Possible formula based on Destination (Region, Country Abbreviation, Country) | calculated from the Location lookup table |
| Possible formula based on Origin (Origin Region, Origin Country Abbreviation, Origin Country Name — added after Coupa Comments) | calculated from the same Location lookup table, using Origin country |
| Tango Source cannot be downloaded / Manual input only | PIC |

- Dates are entered and shown as **DD/MM/YYYY**. Clicking a date field opens a small **calendar** (month arrows,
  Today, Clear) that fills the date in that format; typing still works, and Escape or a click outside closes it.
  Imported dates that can only be month-first (10/16/2026) are read as MM/DD/YYYY.
- **Two invoice dates:** some countries use two. *Country Invoicing Date 2* and *Document Date 2* are optional fields
  next to the first date. A cell like `10/16/2026 - 10/14/2026` in an imported file fills both (if either date can only
  be month-first, both are read MM/DD/YYYY; otherwise DD/MM/YYYY). The Excel / CSV output keeps the tracker's one
  column and writes `16/10/2026 - 14/10/2026` there, which imports back into the two fields.
- **Priority (SLA)** is calculated from the days since Last POD / ATD (to today, or to the GBS Inv Date once billed):
  On time (GREEN, up to 10 days), Priority (AMBER, >10), High Priority (RED, >14), 1st Escalation (WARNING BWC, >70),
  2nd Escalation (BWC, >80), 3rd Escalation (BEYOND BWC, >90). The day limits are set on **BWC & SLA rules**.
  Priority shows as a coloured badge in the task list, on the task page and in the Excel output.
- **Automatic GBS billing columns**: GBS Inv Date = the day the GBS Invoice Number is entered (cleared if removed);
  Updated as of = the day details change; Billing Status = Billed / Unbilled from the GBS Invoice Number;
  Risk = YES when more than 70 days from POD (the 1st Escalation limit); FUP = HAWB. STT cannot be edited once created.
- **Mandatory fields** (red *): Supplier Voucher, Country Ref, Asset ID - CNU, PUP, Lane ID (CTN) always; Billing
  Rejection Reason (error code, list on the task page) and GBS Comment while unbilled; Document Number, Amount Billed by
  Country and Amount Billed to AWS once billed. **Save progress** always saves (with a reminder); the final **Save**
  (or setting the status to Completed) asks for the ones the user can fill. Columns filled by reports are only reminded.
  Mandatory fields are listed first on each step, and **Next** (or clicking a later step) is blocked until the
  mandatory fields on the current and earlier steps are filled: the empty ones turn red and are listed above the form.
  **Back** and **Save progress** always work; a task reopened on a later step goes back to the first unfinished step.
- **Import source reports** (Import page) with a preview before anything is saved:
  1. **Tango landing page** (main) creates one task per STT; an STT already in the tool only gets its empty Tango columns filled.
  2. **Coupa report** (main) updates Coupa Status, GBS Invoice Number, Billing Rejection Reason, GBS Inv Date,
     Amount Billed to AWS (from "Total") and
     **Coupa Comments** (from "Comments"; a column added after the tracker columns). Matched on GBS Invoice Number or on
     the HAWB at the start of "Bill of Lading"; it fills PUP (from "Pick Up Date") only if empty.
  3. **Coupa - Payee Central report** (optional) sets **AWS Payment Month** from "Cash Month" (202701 is saved as
     the month number 1), matched on "Invoice #" = GBS Invoice Number. Every row is used, whatever its Invoice Status.
  4. **Billing CT (SBI) report** (optional) only fills columns that are still empty, matched on STT or HAWB
     ("Country-Doc#" fills Supplier Voucher). Its shifted columns
     ("Inv. TANGO Partner ID" to "Mode") and placeholders like "SBI DATE" are ignored.
  Upload any of them. The column mappings are at the top of `sources.py`.
  - **When a report's template changes**: columns are found by header name (capitals, spaces and punctuation ignored),
    so moved columns, new extra columns, a header row lower down or a renamed/added sheet need no change.
    **Every import first asks about the columns it could not find by name, and only those**: the **Match columns**
    step lists each missing column with a best guess (e.g. "Origin" for Origin Country) or "— not in this file —".
    The picks are saved on **Import > Column names** and the import goes on to the preview. A file that has every
    column goes straight to the preview. The preview warns when a column that the previous file of that report had is
    missing, and lists the columns left empty. The new tasks table shows what each Origin and Destination
    converts to (country · region), or "Not recognised" when it needs a row on the Location lookup page.
  - **Large files**: the monthly Coupa export (~360,000 rows, 84 MB) previews in about 15 seconds; only the columns the
    import uses are kept. Uploads up to 400 MB are accepted; start the tool with `MAX_UPLOAD_MB=600` (for example) to raise it.
  - If a data sheet was saved empty (its rows refresh from a connection when Excel opens it), the rows kept with its pivot
    table are used instead.
- **Region / Country Abbreviation / Country / Country Code** fill from the Destination country. Tango gives airport or
  city codes (SIN, NRT, CGK, TPE, PVG…); these, ISO country codes and country names are recognised by the built-in
  table in `places.py` (regions APAC, EMEA, NAMER, LATAM). A row on the Location lookup page always wins (for origin and destination), and that
  page lists destinations in tasks that are not recognised. BWC is the Billing Window Close Date (Billing CT
  report); without it BWC is **calculated** from the rule on **Admin > BWC rule** (default: Last POD / ATD + 90 days;
  the start date and number of days can be changed) and the task page shows how each BWC was worked out.
  The team's **port list** (45 ports: Country Code, Country, Port, 3-Letter Code, e.g. AU · Australia · Sydney · SYD) is
  added to the Location lookup once, with the Port name shown there and in the Home location tool; rows you edit or
  delete are left as you set them.
  The lookup also finds a row by its **Port name** ("Sydney", "Tokyo Narita", "Bali", "Phnom Penh"), for the Home tool and for
  Origin / Destination country on tasks. A name that fits two airports ("Tokyo", "Seoul") is not guessed.
  PIC, WL Date and Week fill when a task is allocated.
- **Mode** is Air / Land / Sea and **Tango Module** is a drop-down: Air Import, Air Export, Land Import/Export,
  Sea Import, Sea Export. Other spellings in imported files are converted (Ocean -> Sea, Road/Truck -> Land,
  Courier -> Air; "AIR EXPORT", "AE", or "Export" with Mode Air -> Air Export); existing tasks are converted at start-up.
  A module that can't be worked out (e.g. just "Air") is kept as it is and shown in the drop-down until it is changed.
  Tango Module only offers the modules of the Mode (Air: Air Import / Air Export; Land: Land Import/Export; Sea: Sea
  Import / Sea Export); changing the Mode clears a module that no longer matches, and a mismatch in a file is reported.
- **"#N/A" cells** (Excel lookup errors) in any imported file are treated as empty: the column is left out, so an
  existing value is kept, and "#N/A" is never stored (existing ones are cleared at start-up).
- **Import a tracker file** (CSV or .xlsx in the tracker layout); headers are matched to column names; optional update of existing tasks by HAWB / Project ID / etc.
  For an Excel file, choosing it lists its sheets and you pick the sheet to import before uploading (the one that looks like
  the tracker is suggested).
  After the import it warns about columns the previous tracker file had that this one doesn't, and lists headers it
  did not recognise.
- **Home** page: find tasks by STT, HAWB, Project ID, GBS invoice, destination, status (plus PIC, BWC, Coupa status and WL Date range under *Extra information*), quick tools (week calculator, BWC check, location lookup), recent activity, upcoming BWC closings and latest updated tasks.
- **Announcements** (Admin and Team Lead, in the menu under General): post a title, short message, optional link, colour (navy, blue or orange for important) and an optional *show until* date. The three newest live announcements appear as a banner strip on everyone's Home page.
- **Billed - Approved lock**: once a task's Coupa Status is *Billed - Approved*, only an Admin or Team Lead can change it. Other roles see it read only, and task lists show a lock icon next to the STT.
- Layout: top bar with the main action and account menu; the side menu (with *Find a page*) is open by default on wide screens. The menu button collapses it to icons and back; the choice is remembered in that browser. On narrow screens it slides over the page.
- **Reports** page (sidebar): pick PIC, status, BWC state and WL Date range, preview, then **Download Excel** (same two-row header layout) or **Download CSV**. Every task list also has **Export shown to Excel** for exactly the rows on screen.
- **Excel output layout** matches the team tracker: blank row 1, headers in row 2 in tracker order (BWC … Amount Billed to AWS), the same header colours (light blue with red text for BWC–Country Code, blue with white text, yellow text on Tango Module / File Type / Region / Country Abbreviation / Country / Document Number, light blue for Coupa Status and AWS Payment Month), Arial, thin borders, the same column widths, and red highlighting of duplicate GBS Invoice Numbers and STT/HAWB. The layout is set in `fields.py` (`SHEET_*`) and `write_tracker_sheet()` in `app.py`.
- **STT is the task identifier**: each STT can exist only once. Imports leave out rows whose STT is already in the tool (or repeats earlier in the file), a task cannot be saved with an STT another task uses, and any older duplicates are removed when the app starts — the first entered task is always kept.
- The tracker itself can be imported: its headers are recognised, the PIC column assigns the task to the matching user, and "NA" is accepted in date columns.
- BWC dates are highlighted red when closed and orange when closing within 7 days.
- Change history per task (who changed what, when).

## Run locally

**Requirement:** Python 3.10 or newer (https://www.python.org/downloads/ — on Windows tick *"Add Python to PATH"* during install).

**Easiest:** download/clone this repo, then double-click **`run_windows.bat`** (Windows) or run **`./run_mac_linux.sh`** (Mac/Linux).

If a company PC shows *"Access is denied"* on first run, its security settings block the private Python
environment (`.venv`); `run_windows.bat` then installs the packages for your Windows user instead and starts the
app. If the packages still can't be installed (usually an office web proxy), the window shows the command to run
with your proxy address.
The first run installs everything; later runs start straight away. The browser opens at http://localhost:5000.

All data is kept in `instance/aws_project.db` in this folder — back up that file to keep your data.

### Share it on the office network (several people at once)
One computer runs AWS Project; everyone else just uses a browser, nothing to install.

1. On the computer that will host it, start it with `run_windows.bat` (or `./run_mac_linux.sh`).
   The window lists the address for colleagues, e.g. `http://10.12.34.56:5000` or `http://YOUR-PC-NAME:5000`.
2. Colleagues on the same network (office LAN or VPN) open that address and log in with their own account
   (create accounts under **Users**).
3. If they can't reach it, the host's firewall is blocking port 5000: right-click **`allow_network_windows.bat`**
   → *Run as administrator* (once). If your company manages the firewall, ask IT to allow inbound TCP port 5000.

Good to know:
- The host computer must stay **on, awake and connected**, with the AWS Project window open. Set sleep to *Never* while plugged in.
- Many people can work at the same time: the app uses a multi-user server (Waitress) and the database queues
  simultaneous saves instead of failing (tested with 12 people saving at once).
- **Two people editing the same task:** fields only one of them changed are merged automatically; if both changed
  the same field, the second person sees who changed it and to what, and decides whether to save over it.
- Keep `instance/aws_project.db` on the host's own disk, **not on a shared network drive** (SQLite can corrupt over network shares).
- A copy of the database is saved every day to `instance/backups/` (last 30 days kept). To restore, stop the app and
  copy a backup over `instance/aws_project.db`.
- If the host's IP address changes after a restart, use the `http://PC-NAME:5000` address, or ask IT for a fixed IP.

The app starts with no sample tasks or users; the Location lookup holds the team's port list. Data comes from your imports and from tasks you add.
If you tried the old demo launcher, its separate `instance/demo.db` is no longer used and can be deleted.

Manual start, if you prefer:
```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```
Open http://localhost:5000 and log in as `admin` / `ChangeMe123!` — **change this password immediately** (or set `ADMIN_USERNAME` / `ADMIN_PASSWORD` before first run).

Environment variables: `SECRET_KEY` (set a fixed value in production), `DATABASE_URL` (default SQLite file), `PORT`, `HOST` (default `0.0.0.0` = reachable on the network; `127.0.0.1` = this computer only), `THREADS` (default 16).

## Customising
- **Logo**: the built-in "DSV GBS - AWS / Billing Control Tower" logo is `static/brand-logo.svg` (login page) and `static/brand-mark.svg` (top bar icon and browser tab icon). To use a different logo instead, save it as `static/logo.svg` or `static/logo.png`.
- **Columns / drop-down values**: `fields.py` (single source of truth for forms, tables, import and export).
- **Formulas** (Week, BWC, Country Code, Region/Country): `formulas.py`.
- **Coupa Status values**: `COUPA_STATUSES` in `fields.py`.

## Tests
```bash
pip install pytest && python -m pytest
```
