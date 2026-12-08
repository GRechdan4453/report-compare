# Weekly Report Compare — how everything is compared

Checks the **Weekly Executive Committee Report** (PDF). It has five tabs, in report order. Code: [app.py](app.py).

| Tab | PDF sections | Always-right source | Also uses |
|---|---|---|---|
| **1.2 Compare** | 1.2 | SQL only: `gold_layer.ops.property_list`, `hpwh.dev.box_score_lead_conversions`, `hpwh.dev.vw_box_score_metrics` | no second file |
| **2.1 Compare** | 2.1 | Pipeline History export (Excel) | no second file |
| **2.3 / 3.1 Compare** | 2.3, 3.1 | LDP Dates export (Excel) | `gold_layer.ops.property_list` (units only) |
| **2.4 Compare** | 2.4 | Pipeline History export (same file as 2.1) | no second file |
| **5.1–5.3 Compare** | 5.1, 5.2, 5.3 | Loan Information Database (CSV) | `gold_layer.ops.property_list`, Prophix |

The PDF is uploaded once and used by all tabs. The sections "Reading the PDF" through "Why it's flagged" (further down) describe the 5.1–5.3 tab.

## How to use it (every Friday)

**1. Get the files**

| File | Where it comes from | Used by |
|---|---|---|
| Weekly Executive Committee Report (PDF) | The Friday report | All tabs |
| Pipeline History (Excel) | The Dev team's Pipeline History workbook. Open it, refresh it (Data → Refresh All), then save | 2.1 and 2.4 (one upload covers both) |
| LDP Dates (Excel) | The LDP Dates export | 2.3 / 3.1 |
| Loan Information Database (CSV) | The Loan Information Database export | 5.1–5.3 |

1.2 needs no extra file; it reads SQL directly. The SQL login (`SQL_SERVER`, `SQL_USERNAME`, `SQL_PASSWORD`) is read from a `.env` file next to `app.py`: copy `.env.example` to `.env` and fill in a **read-only** login (never commit `.env`). If there's no `.env` there, the app falls back to one in the folder above. The machine must be able to reach the SQL MI. You also need the Microsoft **ODBC Driver 18 for SQL Server** installed.

**2. Set up (first time only)** in PowerShell. You need Git, Python 3.10 or newer, and access to the GitHub repo. Replace `path\to` with the folder you want the app in.

```powershell
cd path\to
git clone https://github.com/GRechdan4453/report-compare.git
cd report-compare
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
```

Then open `.env` and fill in your read-only SQL login.

**Start the app** (every time), from the `report-compare` folder:

```powershell
venv\Scripts\python.exe -m streamlit run app.py
```

**Get the latest version** (when the app has been updated), from the `report-compare` folder:

```powershell
git pull
venv\Scripts\python.exe -m pip install -r requirements.txt
```

It opens at http://localhost:8501. If that port is busy, the terminal shows the one it picked. Stop it with Ctrl+C.

**3. Upload**
- Upload the PDF in the box at the top. Every tab shares it.
- Open each tab and upload that tab's file. A tab says what it's missing until it has everything.
- The page shows "Report data as of …", the PDF's Data As of date. The NOI window, the 2.1 month and the 2.4 90-day window all follow it.

**4. Read the results** (each tab)
- **Counts** at the top: mismatches, PDF rows not found in the source, and source rows missing from the PDF.
- **Field mismatches:** one row per wrong cell, with *PDF value*, *Should be*, *Compared with* (the source and column the right value came from) and *Why*. Use **Filter fields** to narrow it down.
- **Lists** of rows that are in one place but not the other.
- **Full report** at the bottom: every PDF table, colored cell by cell. Green = matches, red = wrong (shows what it should be and why), white = not checked.
- **Download Excel** (in each tab) saves that tab's colored tables and lists.

**Export everything:** **Download all results (Excel)** at the top of the page saves one workbook with every tab that has results (`report_compare_all_<as-of date>.xlsx`):
- **Summary:** one row per tab, with its number of mismatches and the size of each list.
- **All mismatches:** every tab's mismatch rows in one sheet, with a **Tab** column first, then PDF value, Should be, Compared with and Why.
- Then for each tab: its lists ("In PDF, not found in …", "Missing from PDF") and its PDF tables, colored green and red like the full report.
- Headers are frozen and columns are sized to fit.

**5. Fix the PDF.** The source files and SQL are always right (see the ground rule below), so every red cell is something to fix in the report. Check these by hand first:
- **2.3 / 3.1 units (APT / BTR / Total):** the sources can disagree. Check Alinos, Pipeline History, property_list and predev to see which one is wrong before changing the PDF.
- **"Partial data" NOI (5.1–5.3):** Prophix doesn't have all 3 months yet, so the number can't be confirmed.

**6. Results stay put.** Refreshing the page keeps them: the run id is in the URL (`?r=…`) and the files are saved under `saved/`. **Clear results** deletes them and empties the uploads. Clear before starting next week's report.

**If something looks off**
- A tab warns that it couldn't reach the database: check VPN or network access to the SQL MI, then press **R** (Rerun) in the app.
- An error right after a code change: stop and restart the app. If it still fails, edit the comment in `cached_read_pdf` in app.py to reset the cache (see Caching below).

**Ground rule:** the SQL tables (1.2), the LDP Dates export (2.3 / 3.1) and the CSV (5.1–5.3) are always right. The app checks whether the **PDF** needs fixing. The databases are used only for fields those files don't have.

## 1.2 Compare (Move-In Tracker)

- **Reading:** the page titled `1.2 `, detected by its `Gross Apps` header. The Projected / Total rows at the bottom are dropped (they have no Fund).
- **Matching:** 1.2 has no ID, so the PDF `Property` must equal `property_list.marketing_name` (case and punctuation ignored). If there's no match, the whole row turns red and is listed under "In PDF, not found in property_list".

| PDF column | Checked against |
|---|---|
| Project Name | `property_list.PropertyName` |
| Fund | `property_list.Fund` |
| Units | `property_list.Unit_Count` |
| Gross Apps | Sum of `hpwh.dev.box_score_lead_conversions.completed` with `ExportDate` ≤ Data As of, for `property_id` = `property_list.EntrataPropertyID`. 0 if there are no rows |
| Leased % | `hpwh.dev.vw_box_score_metrics.[Leased_%]` on `SNAPDate` = Data As of, shown to 1 decimal like the report. Blank if there's no row. This is a third object beyond the two tables named: Leased % can't be built from the lead-conversion counts, and this view matched all 9 properties on 12/3/26 |

- **Source rule (user's call):** box score is used only for Gross Apps and Leased %; everything else comes from `property_list`, because it's the table that gets updated.
- **Not checked (user's call):** every column after Leased %: Number Of Delays, Total Days Delayed, 1st Scheduled Move In, Last Week, This Week, and the monthly columns.

## 2.1 Compare (Land Sourcing)

Source: the Pipeline History workbook (the Dev team's GANTT history). It's always right.

- **Stages:** GANTT `K Status` (trimmed) `PSA` = Under Contract, `LOI` = PSA Negotiations. `Closed` isn't in the pipeline.
- **Month (user's call):** only the column for the report's Data As of month is checked (Dec 2026 now, Jan 2027 next month). The full report shows only Metric and that month; earlier months are dropped from the view.
- **Snapshot:** each region's latest GANTT snapshot on or before the Data As of date. The `Final` source is skipped because it's a stale May archive. Units come from the GANTT `Units` column.

| PDF item | Should equal |
|---|---|
| Projects / Units in Pipeline: Under Contract, PSA Negotiations, Total | Count and sum of `Units` for PSA, LOI and PSA + LOI rows in that month's snapshot |
| LOIs Executed / PSAs Executed | Number of rows in `Latest Pipeline Info` whose `LOI` / `PSA` date falls in that month (the whole month, matching how the report counts it; this includes dates after the as-of date) |
| State breakdown (Properties / Units for each stage, Total row) | Current snapshot grouped by `State` |
| Project lists (PSA Negotiations, Under Contract) | Each name has that stage in the current snapshot. A name in the export but missing from the PDF is listed |

- `0` shows as `-` in the monthly table.
- **Not checked:** every month except the as-of month; Prospective (Sites Sourced), LOIs Issued and the LOIs Issued list (the report says these come from Alinos, which isn't in the export).

## 2.3 / 3.1 Compare

- **Reading:** pages titled `2.3 ` / `3.1 `. 2.3 is detected by the `Shovel In Ground date` header, 3.1 by `Est.Vert Start`. Total and Deliveries rows are dropped.
- **LDP Dates export:** the header row is the one containing `Project #` (the title rows above it are skipped). Dates are compared as m/d/yyyy.
- **Matching:** the PDF `Project ID` must equal the export's `Project #`. If there's no match, the whole row turns red and is listed under "In PDF, not found in LDP Dates".

| PDF column (2.3) | PDF column (3.1) | Checked against |
|---|---|---|
| State | | LDP Dates `State` |
| LDP Projected Date | Projected LDP | LDP Dates `LDP/General Site` |
| LDP Status | LDP Status | LDP Dates `LDP/General Site Status` |
| Shovel In Ground date | | LDP Dates `SIG/Early Work` |
| Utilities | | LDP Dates `Utilities` |
| Off-Site | | LDP Dates `Off-Site` |
| Mobilization (Projected / Actual) | | LDP Dates `Mobilization` |
| | Est. Vert Permit | LDP Dates `Est. Vertical Permit` |
| | Est.Vert Start | LDP Dates `Vertical Start` |
| Site Notes | Notes | LDP Dates `Site Notes` / `Vertical Notes` |
| Contract Status | | **Closed** if LDP Dates `Contract Land Closing` ≤ the report's Data As of date, otherwise **Under Contract** (matched all 22 rows on 12/3/26) |
| APT / BTR / Total | APT / BTR / Total | `property_list`: `Apartment_Units` / `Townhome_Units + Cottage_Units + Duplex_Units` / `Unit_Count` (LDP Dates has no units). Uncolored if the ID isn't in `property_list` (e.g. 262152, 262144). A red unit cell's *Why* adds: check Alinos, Pipeline History, property_list and predev to see which one is wrong. The sources can disagree, and a person checks them by hand (user's call) |
| Monthly columns (Dec 2026 …) | Monthly columns | The row's own Total must sit in the month of LDP Dates `SIG/Early Work` (2.3) or `Vertical Start` (3.1), and every other month must be `-` |

- **Not checked:**
  - Project Name: the PDF uses its own shortened names, which match neither the export nor `property_list`.
  - Property Name (2.3): newer than `property_list`, which mostly says TBD.
  - The reverse direction (projects in the export that should be in the PDF), because the report's filter rules are approximate.

## 2.4 Compare (Projected Upcoming Closings)

Source: the `Latest Pipeline Info` sheet of the Pipeline History export (Active rows). Rows are matched on Project ID = `Project #`.

| PDF column | Should equal |
|---|---|
| Project Name | `Project Name` |
| Property Name | `Marketing Name` |
| APT / BTR / Total | `Total Apartments` / `BTR` / `Units` (`0` shows as `-`) |
| Projected Closing Date | `Projected Land Closing` |
| State | `State` |
| Fund | `Fund`, with `OZ 1.0` / `OZ 2.0` read as `OZ I` / `OZ II` |
| Land Price | `Land Purchase Price` |
| Needed To Close | Land Price (export) + the PDF's Reimbursement − the PDF's Earnest Money |
| TOTAL row | Sum of the rows: APT / BTR / Total from the export, Needed To Close from the formula above |

- **Missing deals:** an Active PSA or LOI deal whose `Projected Land Closing` falls within 90 days of the Data As of date, but which isn't in the PDF, is listed.
- **Not checked:** Earnest Money and Potential Project Reimbursement. The report says they come from Finance, which isn't in the export.

## Sources

| Source | What it's used for |
|---|---|
| PDF, sections 5.1, 5.2, 5.3 | The report being checked |
| CSV (Loan Information Database) | Loan terms: dates, amounts, rates, lender, stage, etc. |
| `gold_layer.ops.property_list` | Property short name, Fund, State, Unit_Count |
| `prophix.dbo.income_statement` + `account_group_mapping` | NOI T3 |

The database login comes from `.env` next to `app.py` (or the folder above): `SQL_SERVER`, `SQL_USERNAME`, `SQL_PASSWORD`.
If the database can't be reached, the app shows a warning and skips the database checks; the CSV checks still run.

## Reading the PDF

- pypdf scans the pages and keeps the ones whose title starts with `5.1 `, `5.2 ` or `5.3 `. pdfplumber then reads the tables on those pages only (about 8 s instead of over a minute).
- The table type is detected from its header:

| Table | Detected by header | CSV Loan Stage it's matched to |
|---|---|---|
| 5.1 Perm & Bridge | `Debt Outstanding` | Active |
| 5.2 Construction | `Step Down` | Active |
| 5.3 Financing Activity | `Signed TS` | The table title above it: Signed Term Sheet / Marketing / Pipeline |
| 5.3 Maturities | `Current Debt` | Active |

- The **"Data As of"** date on the 5.x pages sets the NOI window (see NOI below).

## Matching a PDF row to a CSV loan

1. **Property ID:** the CSV `Project ID` must start with the PDF ID. A prefix is enough because the PDF cuts off long IDs (`246001 / 266016 - AP`).
2. **Loan Stage:** it must equal the table's stage (see above).
   - 5.3 Financing Activity only: if there's no loan in that stage, the app falls back to the same ID in any pipeline stage (Signed Term Sheet / Marketing / Pipeline), and the Stage check flags the difference.
3. **Several loans for one ID** (e.g. 241157 Villas Bergen Woods): narrowed by Maturity Date, then Debt Commitment, then Loan/Ask, then Current Debt vs PME Balance.
4. **No match:** the whole row turns red and is listed under "In PDF, not found in CSV".
5. **CSV loans missing from the PDF:** CSV loans in the stages that appear in the PDF but not matched to any PDF row. For Active loans, only Bridge / Permanent / Construction count; autos, equipment and real estate are ignored.

## Field-by-field

### Checked against the CSV row

| PDF column | CSV column | Tables |
|---|---|---|
| Maturity Date | Maturity Date | 5.1, 5.2, Maturities |
| Debt Commitment | Debt Commitment | 5.1, 5.2 |
| Debt Outstanding | PME Balance | 5.1 |
| Current Debt | PME Balance | Maturities |
| Type | Loan Type | 5.1, Maturities |
| Lender | Lender | all |
| Spread | Spread | all |
| Rate | Interest Rate | 5.1, 5.2 |
| Amort | I/O or Amortizing | 5.1, 5.2 |
| Debt Service | Debt Service | 5.1 |
| Step Down | Interest - StepDown | 5.2 |
| Trigger | Interest - StepDown Trigger | 5.2 |
| DSCR Covenant | DSCR Covenant | 5.1, 5.2 |
| Debt Yield | DebtYield | 5.1, 5.2 |
| Testing Begins | Testing Begins | 5.1, 5.2 |
| Testing Frequency | Testing Frequency | 5.1, 5.2 |
| Interest Reserve | Interest Reserve Balance | 5.1, 5.2 |
| Prepayment Lockout | Prepayment/Lockout | 5.1, 5.2 |
| Budget/Value | Cost basis | 5.3 Activity |
| Loan/Ask | Loan/Ask | 5.3 Activity |
| LTC | LTC | 5.3 Activity |
| Lead | Lead | 5.3 Activity |
| Counsel | Counsel | 5.3 Activity |
| Status | Status % (pre-closing) | 5.3 Activity |
| Signed TS | TS Signed Date | 5.3 Activity |
| Target Close | Target Close | 5.3 Activity, Maturities |
| Stage (the table the row is in) | Loan Stage | 5.3 Activity |

### Special rules

- **Property / Project name:** must equal `property_list.Property_ShortName` for the ID. If the ID isn't in `property_list` or has no short name (HP-owned or land entities such as VKS QOZB, LLC), it's checked against the CSV `Legal Entity` instead.
- **Fund:** the PDF must equal the CSV `Ownership Group`, translated to the report's fund names first. If `property_list.Fund` disagrees with the CSV, it's added to the reason as a note (e.g. `Different value; property_list says JV`), but it never decides the color.

| CSV Ownership Group | Report Fund |
|---|---|
| Fund 1–6 | WFH I–VI |
| Fund I–VI (roman) | WFH I–VI |
| Fund OZ 1, OZ 2 | OZ I, OZ II |
| PGBWQOF | QOF |
| anything else (HP, …) | unchanged |

- **DSCR (5.1):** must equal PDF `NOI T 3 Annualized` ÷ CSV `Debt Service`, rounded to 2 decimals. If Debt Service is 0 or blank, DSCR should be 0. (The CSV's own DSCR column is mostly 0 or blank, so it isn't used.)
- **NOI T 3 Annualized (5.1, 5.2):** checked against Prophix, using the same rules as the team's NOI validation query:
  - **Window:** the 3 full months before the report's "Data As of" month (as of 12/3/26 → 9/1/26 to 11/30/26).
  - **NOI** = Income − Expenses − unmapped accounts (except `9100-0045`), × 4, rounded to the dollar.
  - **Matching (by code, not name, since one property can have several names):** Loan CSV Project ID → `property_list.HPPropertyID` → accounting code → Prophix `income_statement.lookup_code`.
    - **Both codes count:** `property_list.New_HPAccountingPropertyID` (current) **and** `HPAccountingPropertyID` (old). Their Prophix rows are added together and rounded once at the end. This is the team's standard (a coworker's query merges "Historical - X" into X). Columbia = COLSCAA "Columbia" + PGCO "Historical - Columbia" = $3,109,465, which matches the report. Beaufort = BEASCAA + PGBF (Historical is $0). It works for any future property that gets a Historical twin, with no hard-coded names.
    - All Prophix names on a code are added together, which covers renames (e.g. PGLV Winder Loganville = Winder Creekside + Winder Midland). Some codes have a different Prophix name: PGGT = Gardenview (Georgetown), PGCH = Abercorn (Preston), PVNA = North Athens Townhomes, PGIVC = Island View Cottages, PGEC = Cleveland, PGCP = Columbus.
    - **Only when `property_list` has no code:** match by name (the PDF name, the `property_list` short name, then `NOI_NAME_ALIASES` in app.py, currently Valleyview → Gypsum).
    - Not used: `hpwh.dev.box_score_availability.lookup_code` (via EntrataPropertyID). It still has the old Historical codes for Columbia and Beaufort, and has no code for properties without an Entrata ID (Gainesville, Durham, Interbay, …). User's call, 2026-12-08: keep `property_list`.
    - The *Compared with* column shows the code used, e.g. `Prophix income_statement lookup_code PGGT (via property_list)`.
  - **Fewer than 3 months in Prophix:** red, "Partial data: Prophix (name) has N of 3 months".
  - **No Prophix data at all:** red if the PDF NOI isn't 0 or blank. Green if the PDF shows $0 (consistent: no NOI anywhere).
  - Negative NOI is shown in parentheses like the report: `($169,679)`.
- **State, Units (5.3 Activity and Maturities):** checked against `property_list.State` / `Unit_Count`. Uncolored if the ID isn't in `property_list`.
- **Combined IDs** (e.g. `246001 / 266016 - APT/TH`, Whites Creek): each 6-digit ID is looked up in `property_list`.
  - Units are added up (405 + 41 = 446).
  - State and Fund are checked only if all parts agree.
  - There's no short name, so the project name is checked against the CSV Legal Entity.

### Not checked yet

- Occupancy %, Trend % (5.3 Maturities)
- HPProperty ID itself (it's the match key)

## When two values count as equal

- **Blank:** blank, `-`, `N/A`, `TBD`, `nan` and the number 0 are all treated as blank, and blank equals blank.
- **Text:** compared lowercased with spaces and punctuation removed (`Key Bank` = `KeyBank`, `Bridge ` = `Bridge`).
- **Dates:** m/d/yyyy, compared as dates.
- **Dollar amounts and other numbers ≥ 100:** `$`, `,` and parentheses for negatives are handled. Equal if within 0.50.
- **Percent fields (Spread, Rate, Debt Yield, Step Down, LTC, Status, …):** used when either side has a `%`.
  - Compared in percentage points. `S + 1.75%`, `1.75%`, `1.75` and `0.0175` are all 1.75%.
  - Equal if within 0.0051 points, because the report rounds to 2 decimals (`5.255%` = `5.26%`).
  - Limitation: a value without `%` can be read either way, so `0.5` matches both 0.5% and 50%.
- **Other small numbers (DSCR, DSCR Covenant, …):** equal if within 0.0001. `75` also equals `0.75`.

## Why it's flagged (red cells)

A red cell shows `PDF value → should be X (reason)`.

| Reason | Meaning |
|---|---|
| Blank in PDF, filled in {source} | The PDF is blank; the source has a value |
| Filled in PDF, blank in {source} | The source is blank; the PDF has a value |
| Off by N percentage points | Percent fields |
| Off by N | Numbers |
| Date off by N days | Dates |
| Different value | Text |
| …; property_list says X | Fund: `property_list` disagrees with the CSV (note only) |
| Partial data / No Prophix data | NOI |

{source} is CSV, property_list or Prophix.

## App behavior

- **Layout:** the PDF upload, then the saved-files bar with **Clear results**, then the five tabs. Each tab except 1.2 has its own second upload; 2.1 and 2.4 share the Pipeline History file.
- **Results page (each tab):** summary counts, the mismatch list (filterable, with *Should be*, *Compared with* and *Why*; *Compared with* names the source file or table and the column the right value came from, e.g. `Loan CSV: Maturity Date`, `property_list: Unit_Count`, `Pipeline History GANTTs 12/03/2026: sum of Units, K Status PSA`), PDF rows not in the CSV, CSV loans not in the PDF, an Excel download (colored report sheets plus lists), and the **full report** at the bottom: every table, colored cell by cell (green = match, red = mismatch, no color = not checked).
- **Saved results:** uploads are saved to `saved/<id>/` (`report.pdf`, `loans.csv`, `ldp.xlsx`, `pipeline.xlsx`, with the original names in `names.json`), and the id goes in the URL (`?r=<id>`), so a refresh keeps the results. **Clear results** deletes them. Opening the app fresh starts blank, but the files stay in `saved/` until cleared.
- **Caching:** parsed PDF tables are cached by file path and modified time. The `property_list` and Prophix queries are cached for 1 hour. If the app errors after a code change because of old cached data, edit the body of `cached_read_pdf` to reset the cache.

## Change log

| Date | Change |
|---|---|
| 2026-12-07 | First version: 5.1/5.2/5.3 PDF vs CSV, matched by ID + stage |
| 2026-12-07 | Red/green full report; *Should be* and *Why*; results survive refresh; Clear button; faster PDF reading |
| 2026-12-07 | Property name vs `property_list` short name |
| 2026-12-07 | Fund: three-way PDF / CSV Ownership Group / `property_list` (replaced below) |
| 2026-12-07 | Percent fields tolerate decimal formats and report rounding |
| 2026-12-07 | DSCR = PDF NOI ÷ CSV Debt Service |
| 2026-12-07 | NOI T3 vs Prophix (team's validation query rules) |
| 2026-12-07 | 5.3: State and Units vs `property_list`; Stage vs CSV Loan Stage |
| 2026-12-07 | Combined IDs look up each part in `property_list` (units summed) |
| 2026-12-07 | NOI: backup match by accounting code (handles renames) and Valleyview → Gypsum pair. $0 with no Prophix data is green. No NOI cell is left unchecked |
| 2026-12-07 | CSV is always right: Fund now checks the PDF against the CSV only (`property_list` is a note). `Fund V` read as WFH V |
| 2026-12-07 | Tabs: **5.x Compare** and new **2.3 / 3.1 Compare** (PDF vs LDP Dates export; units vs `property_list`; monthly columns vs SIG / Vertical Start month) |
| 2026-12-07 | 2.3 / 3.1: removed `property_list`; the tab compares the PDF with LDP Dates only (units not checked) |
| 2026-12-07 | 2.3 / 3.1: `property_list` back for APT / BTR / Total only (user's call); everything else still vs LDP Dates |
| 2026-12-07 | New **1.2 Compare** tab (SQL only: property_list, box score lead conversions, box score metrics). Tabs ordered 1.2, 2.3 / 3.1, 5.1–5.3; "5.x" renamed "5.1–5.3" |
| 2026-12-07 | 1.2: This Week vs `property_list.anticipated_co_date`; box score only for Gross Apps / Leased % |
| 2026-12-07 | 1.2: columns after Leased % no longer checked (This Week and monthly checks removed) |
| 2026-12-07 | New **2.1 Compare** tab vs the Pipeline History export (GANTT month-end snapshots; Alinos rows not checked) |
| 2026-12-07 | 2.1: only the Data As of month's column is checked (earlier months white) |
| 2026-12-07 | 2.1: the monthly table shows only Metric and the as-of month |
| 2026-12-08 | New **2.4 Compare** tab vs Pipeline History (Latest Pipeline Info); shares the 2.1 upload |
| 2026-12-08 | All tabs: mismatch list gains a *Compared with* column (source and column of the right value) |
| 2026-12-08 | NOI: matched by accounting code first (`New_HPAccountingPropertyID`, else `HPAccountingPropertyID`); names only when there's no code. box_score_availability codes rejected (stale Historical codes) |
| 2026-12-08 | 2.3 / 3.1: APT / BTR / Total mismatches tell the reviewer to check Alinos, Pipeline History, property_list and predev by hand |
| 2026-12-08 | Added a "How to use it" section (files, running, uploading, reading results, fixing the PDF) |
| 2026-12-08 | "Download all results (Excel)" at the top: one workbook with Summary, All mismatches (with Tab column), and every tab's lists and colored tables |
| 2026-12-08 | Ready for a repo: `.gitignore` (leaves out `.env`, `saved/`, caches), `.env.example`; `.env` next to app.py is read first |
| 2026-12-08 | Setup now clones the GitHub repo (venv inside the clone, copy .env.example) and shows how to pull updates |
| 2026-12-08 | NOI: a property's current and old (Historical) codes are added together, rounded once (team's standard). Columbia now matches ($3,109,465) |
