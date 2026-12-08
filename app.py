"""Weekly Executive Committee Report checks: 1.2 vs SQL (property_list + box score),
2.3 / 3.1 vs the LDP Dates export, 5.1-5.3 vs the Loan Information Database CSV."""
import io
import json
import re
import shutil
import uuid
from datetime import datetime
from pathlib import Path

import pandas as pd
import pdfplumber
import pypdf
import streamlit as st

LOAN_TYPES = {"bridge", "permanent", "construction"}
SAVE_DIR = Path(__file__).parent / "saved"  # uploads kept here so a page refresh keeps the results

# PDF column -> CSV column, per table. Columns not listed (NOI, DSCR, State, Units, Occupancy...) need SQL.
SECTIONS = {
    "5.1 Perm & Bridge": {
        "detect": "Debt Outstanding",
        "stage": "Active",
        "cols": {
            "Maturity Date": "Maturity Date", "Debt Commitment": "Debt Commitment",
            "Debt Outstanding": "PME Balance", "Type": "Loan Type", "Lender": "Lender",
            "Spread": "Spread", "Rate": "Interest Rate", "Amort": "I/O or Amortizing",
            "Debt Service": "Debt Service", "DSCR Covenant": "DSCR Covenant",
            "Debt Yield": "DebtYield", "Testing Begins": "Testing Begins",
            "Testing Frequency": "Testing Frequency", "Interest Reserve": "Interest Reserve Balance",
            "Prepayment Lockout": "Prepayment/Lockout",
        },
        "sql": [],
    },
    "5.2 Construction": {
        "detect": "Step Down",
        "stage": "Active",
        "cols": {
            "Maturity Date": "Maturity Date", "Debt Commitment": "Debt Commitment",
            "Lender": "Lender", "Spread": "Spread", "Step Down": "Interest - StepDown",
            "Trigger": "Interest - StepDown Trigger", "Rate": "Interest Rate",
            "Amort": "I/O or Amortizing", "DSCR Covenant": "DSCR Covenant",
            "Debt Yield": "DebtYield", "Testing Begins": "Testing Begins",
            "Testing Frequency": "Testing Frequency", "Interest Reserve": "Interest Reserve Balance",
            "Prepayment Lockout": "Prepayment/Lockout",
        },
        "sql": [],
    },
    "5.3 Financing Activity": {
        "detect": "Signed TS",
        "stage": None,  # taken from the table title (Signed Term Sheet / Marketing / Pipeline)
        "cols": {
            "Budget/Value": "Cost basis", "Loan/Ask": "Loan/Ask", "LTC": "LTC",
            "Spread": "Spread", "Lender": "Lender", "Lead": "Lead", "Counsel": "Counsel",
            "Status": "Status % (pre-closing)", "Signed TS": "TS Signed Date ",
            "Target Close": "Target Close",
        },
        "sql": [],
    },
    "5.3 Maturities": {
        "detect": "Current Debt",
        "stage": "Active",
        "cols": {
            "Current Debt": "PME Balance", "Spread": "Spread", "Type": "Loan Type",
            "Lender": "Lender", "Target Close": "Target Close", "Maturity Date": "Maturity Date",
        },
        "sql": ["Occupancy %", "Trend %"],
    },
}


# 2.3 / 3.1: PDF column -> LDP Dates column. "anchor" = date whose month the units go in.
DEV_SECTIONS = {
    "2.3 Projected Site Work Starts": {
        "detect": "Shovel In Ground date",
        "anchor": "SIG/Early Work",
        "cols": {
            "State": "State", "LDP Projected Date": "LDP/General Site", "LDP Status": "LDP/General Site Status",
            "Shovel In Ground date": "SIG/Early Work", "Utilities": "Utilities", "Off-Site": "Off-Site",
            "Mobilization (Projected / Actual)": "Mobilization", "Site Notes": "Site Notes",
        },
    },
    "3.1 Projected Vertical Starts": {
        "detect": "Est.Vert Start",
        "anchor": "Vertical Start",
        "cols": {
            "Projected LDP": "LDP/General Site", "LDP Status": "LDP/General Site Status",
            "Est. Vert Permit": "Est. Vertical Permit", "Est.Vert Start": "Vertical Start", "Notes": "Vertical Notes",
        },
    },
}
MONTH_COL = re.compile(r"[A-Z][a-z]{2} \d{4}")  # "Dec 2026"
MOVE_IN = "1.2 Move-In Tracker"  # detected by its "Gross Apps" header; rows are matched by property name
CLOSINGS = "2.4 Projected Upcoming Closings"  # detected by its "Needed To Close" header
LAND, LAND_STATES, LAND_LISTS = "2.1 Land Sourcing", "2.1 Pipeline by State", "2.1 Pipeline Projects"


def clean_header(h):
    return re.sub(r"\s+", " ", str(h or "")).strip()


def read_pdf(file):
    """Return ({section: DataFrame} for the 2.3 / 3.1 / 5.1 / 5.2 / 5.3 tables, the report's "Data As of" date)."""
    out, asof = {}, None
    # pypdf finds the 5.x pages fast; pdfplumber (slow but good at tables) only reads those
    pages = []
    for i, p in enumerate(pypdf.PdfReader(file).pages):
        text = p.extract_text() or ""
        if text.lstrip().startswith(("1.2 ", "2.1 ", "2.3 ", "2.4 ", "3.1 ", "5.1 ", "5.2 ", "5.3 ")):
            pages.append(i)
            m = re.search(r"Data As of:\s*(\d{1,2}/\d{1,2}/\d{2,4})", text)
            if m and asof is None:
                asof = pd.to_datetime(m[1]).date()
    with pdfplumber.open(file) as pdf:
        for page in (pdf.pages[i] for i in pages):
            if (page.extract_text() or "").lstrip().startswith("2.1 "):
                out.update(read_land_page(page))
                continue
            for table in page.extract_tables():
                hdr_i = next((i for i, r in enumerate(table[:3]) if any(
                    clean_header(c) in ("HPProperty ID", "HPProject ID", "Project ID", "Property") for c in r)), None)
                if hdr_i is None:
                    continue
                header = [clean_header(c) for c in table[hdr_i]]
                name = next((s for s, cfg in (SECTIONS | DEV_SECTIONS).items() if cfg["detect"] in header), None)
                if "Gross Apps" in header:
                    name = MOVE_IN
                if "Needed To Close" in header:
                    name = CLOSINGS
                if not name:
                    continue
                df = pd.DataFrame(table[hdr_i + 1:], columns=header)
                if name == MOVE_IN:
                    df = df[df["Fund"].fillna("").str.strip() != ""]  # drops the Projected / Total rows
                elif name == CLOSINGS:
                    df = df[df["Project Name"].fillna("").str.strip() != ""]  # keeps the TOTAL row
                elif name in DEV_SECTIONS:
                    df = df[df["Project ID"].fillna("").str.match(r"\s*\d")]  # drops Total / Deliveries rows
                else:
                    df = df.rename(columns={"HPProject ID": "HPProperty ID"})
                    df = df[df["HPProperty ID"].fillna("").str.strip() != ""]
                    # 5.3 activity tables carry their stage in the title row above the header
                    title = " ".join(c for c in table[0] if c) if hdr_i else ""
                    df["_stage"] = SECTIONS[name]["stage"] or clean_header(title)
                df["_page"] = page.page_number
                out[name] = pd.concat([out.get(name), df], ignore_index=True)
    return out, asof


def read_land_page(page):
    """2.1: monthly table (from text lines), project lists and state breakdown (from tables)."""
    out, months, rows = {}, None, []
    for line in (page.extract_text() or "").splitlines():
        if months is None and MONTH_COL.match(line):
            months = MONTH_COL.findall(line)
            continue
        m = re.fullmatch(r"(\D.*?)\s+((?:[\d,]+|-)(?:\s+(?:[\d,]+|-))*)", line.strip())
        if months and m and len(m[2].split()) == len(months):
            rows.append([m[1]] + m[2].split())
    if rows:
        out[LAND] = pd.DataFrame(rows, columns=["Metric"] + months)
    for table in page.extract_tables():
        head = [clean_header(c) for c in table[0]]
        if "LOIs Issued" in head:
            out[LAND_LISTS] = pd.DataFrame(table[1:], columns=["#"] + head[1:])
        elif len(table) > 1 and clean_header(table[1][0]) == "State":
            out[LAND_STATES] = pd.DataFrame(table[2:], columns=[
                "State", "Under Contract Properties", "Under Contract Units",
                "PSA Negotiations Properties", "PSA Negotiations Units"])
    for df in out.values():
        df["_page"] = page.page_number
    return out


@st.cache_data(show_spinner=False)
def cached_read_pdf(path, mtime):  # mtime in the key so a re-upload is re-read
    tables, asof = read_pdf(path)  # editing this body resets Streamlit's cache for it (v5: 2.4)
    return tables, asof


BLANKS = {"", "-", "nan", "none", "n/a", "na", "tbd"}


def norm(v):
    """Normalize a cell to a float, a date, a compact text string, or None."""
    s = re.sub(r"\s+", " ", str(v if v is not None else "")).strip()
    if s.lower() in BLANKS:
        return None
    try:
        return datetime.strptime(s, "%m/%d/%Y").date()
    except ValueError:
        pass
    num = re.sub(r"^S\s*\+\s*", "", s).replace("$", "").replace(",", "")
    neg = num.startswith("(") and num.endswith(")")
    num = num.strip("()")
    pct = num.endswith("%")
    try:
        x = float(num.rstrip("%"))
        x = -x if neg else x
        return None if x == 0 else (x / 100 if pct else x)
    except ValueError:
        return re.sub(r"[^a-z0-9]", "", s.lower())


def pct_gap(a, b):
    """Gap in percentage points between two rates, whatever way they're written.
    "1.75%", "1.75" and "0.0175" are all read as 1.75%. None if either isn't a number."""
    def as_pct(v):
        x = norm(v)
        if not isinstance(x, float):
            return None
        return {x * 100} if "%" in str(v) else {x, x * 100}  # no % sign: could be 1.75 or 0.0175
    pa, pb = as_pct(a), as_pct(b)
    return min(abs(x - y) for x in pa for y in pb) if pa and pb else None


def same(a, b):
    if "%" in str(a) + str(b) and (gap := pct_gap(a, b)) is not None:
        return gap <= 0.0051  # report shows 2 decimals, so allow rounding (5.255% -> 5.26%)
    a, b = norm(a), norm(b)
    if isinstance(a, float) and isinstance(b, float):
        tol = 0.5 if max(abs(a), abs(b)) >= 100 else 1e-4
        # "75%" (0.75) vs "75" — same number written differently
        return any(abs(x - y) <= tol for x, y in ((a, b), (a * 100, b), (a, b * 100)))
    return a == b


def reason(pdf_val, csv_val, src="CSV"):
    """Plain-English explanation of why two values don't match."""
    a, b = norm(pdf_val), norm(csv_val)
    if a is None:
        return f"Blank in PDF, filled in {src}"
    if b is None:
        return f"Filled in PDF, blank in {src}"
    if isinstance(a, float) and isinstance(b, float):
        if "%" in str(pdf_val) + str(csv_val) and (gap := pct_gap(pdf_val, csv_val)) is not None:
            return f"Off by {gap:.2f} percentage points"
        return f"Off by {abs(a - b):,.2f}"
    if hasattr(a, "year") and hasattr(b, "year"):
        return f"Date off by {abs((a - b).days)} days"
    return "Different value"


def pick_csv_row(pdf_row, cands):
    """Several loans can share an ID: narrow by maturity date, then by amount."""
    for pdf_col, csv_col in (("Maturity Date", "Maturity Date"), ("Debt Commitment", "Debt Commitment"),
                             ("Loan/Ask", "Loan/Ask"), ("Current Debt", "PME Balance")):
        if len(cands) <= 1:
            break
        if pdf_col in pdf_row and norm(pdf_row[pdf_col]) is not None:
            narrowed = cands[cands[csv_col].apply(lambda v: same(v, pdf_row[pdf_col]))]
            if len(narrowed):
                cands = narrowed
    return cands.iloc[0] if len(cands) else None


def sql_rows(database, query, *params):
    """Run a query on the SQL MI (login from the project .env). None if the DB can't be reached."""
    import os
    import pyodbc
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")  # .env next to app.py wins
    load_dotenv(Path(__file__).parent.parent / ".env")  # fallback: the folder above (original setup)
    try:
        with pyodbc.connect(
            f"DRIVER={{ODBC Driver 18 for SQL Server}};DATABASE={database};Encrypt=yes;TrustServerCertificate=yes;"
            f"SERVER={os.getenv('SQL_SERVER')};UID={os.getenv('SQL_USERNAME')};PWD={os.getenv('SQL_PASSWORD')}",
            timeout=20,
        ) as cn:
            return cn.cursor().execute(query, *params).fetchall()
    except pyodbc.Error:
        return None


@st.cache_data(ttl=3600, show_spinner=False)
def load_property_list():
    """HPPropertyID -> (short name, fund, state, unit count, accounting codes) from gold_layer.ops.property_list.
    Codes = (New_HPAccountingPropertyID, HPAccountingPropertyID); the old one can be a "Historical" twin."""
    rows = sql_rows("gold_layer", "SELECT HPPropertyID, Property_ShortName, Fund, State, Unit_Count, "
                                  "New_HPAccountingPropertyID, HPAccountingPropertyID FROM ops.property_list")
    return None if rows is None else {
        str(r[0]).strip(): (r[1] or "", r[2] or "", r[3] or "", "" if r[4] is None else str(r[4]),
                            tuple(dict.fromkeys(c.strip().upper() for c in (r[5], r[6]) if c and c.strip())))
        for r in rows}


def name_key(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


@st.cache_data(ttl=3600, show_spinner=False)
def load_noi(start, end):
    """Prophix T3 NOI x4, same rules as the team's NOI validation query.
    Returns {"name": {name_key: raw}, "code": {lookup_code: raw}}, raw = (names, months, 3-month total);
    turn raws into a result with noi_hit. By code adds up every property name on that code (renames)."""
    rows = sql_rows("prophix", """
        SELECT i.property_name, i.lookup_code, CAST(i.post_month AS DATE),
               SUM(CASE WHEN m.account_group = 'Income' THEN i.amount
                        WHEN m.account_group = 'Expenses' THEN -i.amount
                        WHEN m.account_group IS NULL AND i.account_number <> '9100-0045' THEN -i.amount
                        ELSE 0 END)
        FROM dbo.income_statement i
        LEFT JOIN dbo.account_group_mapping m ON i.account_number = m.account_number
        WHERE CAST(i.post_month AS DATE) BETWEEN ? AND ?
        GROUP BY i.property_name, i.lookup_code, CAST(i.post_month AS DATE)""", start, end)
    if rows is None:
        return None
    out = {"name": {}, "code": {}}
    for kind, key_of in (("name", lambda r: name_key(r[0])), ("code", lambda r: (r[1] or "").strip().upper())):
        groups = {}
        for r in rows:
            g = groups.setdefault(key_of(r), [set(), set(), 0.0])
            g[0].add(r[0]); g[1].add(r[2]); g[2] += float(r[3] or 0)
        out[kind] = {k: (n, m, total) for k, (n, m, total) in groups.items() if k}
    return out


def noi_hit(raws):
    """Merge raw NOI groups (e.g. a property's current and Historical codes), rounding once at the end
    like the team's query -> (names, month_count, annualized_noi), or None."""
    raws = [r for r in raws if r]
    if not raws:
        return None
    names, months = set().union(*(r[0] for r in raws)), set().union(*(r[1] for r in raws))
    return " + ".join(sorted(names)), len(months), round(sum(r[2] for r in raws) * 4)


def money(x):
    return f"(${-x:,.0f})" if x < 0 else f"${x:,.0f}"  # report style: negatives in parentheses


# PDF name -> Prophix name, only where neither the name nor the accounting code links them
NOI_NAME_ALIASES = {"Valleyview": "Gypsum"}


def t3_window(asof):
    """The 3 full months before the report's as-of month (as of 12/3/26 -> 9/1/26 to 11/30/26)."""
    first = pd.Timestamp(asof.replace(day=1))
    return (first - pd.DateOffset(months=3)).date(), (first - pd.Timedelta(days=1)).date()


ROMAN = {"1": "I", "2": "II", "3": "III", "4": "IV", "5": "V", "6": "VI"}


def report_fund(group):
    """CSV Ownership Group -> the fund name the report uses ("Fund 4" -> "WFH IV", "Fund OZ 1" -> "OZ I")."""
    g = str(group if pd.notna(group) else "").strip()
    if m := re.fullmatch(r"Fund (\d)", g):
        return f"WFH {ROMAN[m[1]]}"
    if re.fullmatch(r"Fund [IV]+", g):  # "Fund V" -> "WFH V"
        return "WFH" + g[4:]
    if m := re.fullmatch(r"(?:Fund )?OZ (\d)", g):
        return f"OZ {ROMAN[m[1]]}"
    return {"PGBWQOF": "QOF"}.get(g, g)


# where the "should be" value comes from, when it isn't the CSV
SOURCE = {"NOI T 3 Annualized": "Prophix", "Property": "property_list", "Project": "property_list",
          "State": "property_list", "Units": "property_list"}
PIPELINE_STAGES = {"signed term sheet", "marketing", "pipeline"}


def lookup_property(props, pid):
    """property_list row for an ID. Combined IDs ("246001 / 266016 - APT/TH") use every part:
    state and fund only if all parts agree, units added up, no short name (falls back to legal entity)."""
    if pid in props:
        return props[pid]
    parts = [props[x] for x in re.findall(r"\d{6}", pid) if x in props]
    if len(parts) < 2:
        return None
    agree = lambda i: parts[0][i] if all(p[i] == parts[0][i] for p in parts) else ""
    units = "" if any(p[3] == "" for p in parts) else str(sum(int(p[3]) for p in parts))
    return "", agree(1), agree(2), units, ()


def compare(pdf_tables, csv, props=None, noi=None):
    csv = csv.copy()
    csv["_id"] = csv["Project ID"].fillna("").str.strip()
    csv["_stage"] = csv["Loan Stage"].fillna("").str.strip().str.lower()
    mismatches, missing, matched_idx = [], [], set()

    for section, df in pdf_tables.items():
        cfg = SECTIONS[section]
        df["_status"] = None
        for i, r in df.iterrows():
            pid = str(r["HPProperty ID"]).strip()
            # long IDs get cut off in the PDF, so a prefix match is enough
            same_id = csv[csv["_id"].str.startswith(pid)]
            cands = same_id[same_id["_stage"] == str(r["_stage"]).lower()]
            if cfg["stage"] is None and cands.empty:
                # 5.3 activity: loan may sit under another pipeline stage in the CSV; the Stage check flags it
                cands = same_id[same_id["_stage"].isin(PIPELINE_STAGES)]
            row = pick_csv_row(r, cands)
            prop = clean_header(r.get("Property") or r.get("Project"))
            if row is None:
                missing.append({"Section": section, "Stage": r["_stage"], "Page": r["_page"],
                                "Property ID": pid, "Property": prop})
                df.at[i, "_status"] = "missing"
                continue
            matched_idx.add(row.name)
            expected = {pdf_col: row[csv_col] for pdf_col, csv_col in cfg["cols"].items() if pdf_col in r}
            if cfg["stage"] is None:
                r["Stage"] = r["_stage"]  # the table it's in: Signed Term Sheet / Marketing / Pipeline
                expected["Stage"] = row["Loan Stage"]
            if "DSCR" in r:
                # DSCR = PDF NOI T3 / CSV Debt Service, rounded like the report
                pdf_noi, ds = norm(r["NOI T 3 Annualized"]) or 0.0, norm(row["Debt Service"]) or 0.0
                expected["DSCR"] = f"{pdf_noi / ds:.2f}" if ds else "0"
            pl_info = lookup_property(props or {}, pid)
            pl_name, pl_fund, pl_state, pl_units, pl_code = pl_info or ("", "", "", "", "")
            if props is not None:
                # short name from property_list; HP/land entities missing there show the legal entity instead
                expected["Property" if "Property" in r else "Project"] = pl_name or row["Legal Entity"]
            if pl_info:
                expected.update({c: v for c, v in (("State", pl_state), ("Units", pl_units)) if c in r})
            noi_note, noi_src = None, "Prophix income_statement"
            if noi is not None and "NOI T 3 Annualized" in r:
                # match on the accounting code (Loan CSV Project ID -> property_list -> income_statement.lookup_code);
                # names only when property_list has no code, since one property can have several names
                if pl_code:
                    # current + old code together: "Historical - X" rows count toward X (team's standard)
                    hit = noi_hit([noi["code"].get(c) for c in pl_code])
                    noi_src = f"Prophix income_statement lookup_code {' + '.join(pl_code)} (via property_list)"
                else:
                    by_name = noi["name"]
                    hit = noi_hit([by_name.get(name_key(prop)) or by_name.get(name_key(pl_name))
                                   or by_name.get(name_key(NOI_NAME_ALIASES.get(prop, "")))])
                    noi_src = "Prophix income_statement property_name (no code in property_list)"
                if hit and hit[1] == 3:
                    expected["NOI T 3 Annualized"] = money(hit[2])
                elif hit:
                    noi_note = (money(hit[2]), f"Partial data: Prophix ({hit[0]}) has {hit[1]} of 3 months")
                elif norm(r["NOI T 3 Annualized"]) is not None:
                    noi_note = ("(no Prophix data)", "No Prophix data for this property")
                else:
                    expected["NOI T 3 Annualized"] = "$0"  # $0 in the PDF and no NOI in Prophix: consistent
            status = {}
            for pdf_col, good in expected.items():
                # None = match, otherwise (correct value, reason)
                status[pdf_col] = None if same(r[pdf_col], good) else (
                    clean_header(good) or "(blank)", reason(r[pdf_col], good, SOURCE.get(pdf_col, "CSV")))
            if noi_note:
                status["NOI T 3 Annualized"] = noi_note
            # Fund: the CSV (Ownership Group) is always right; property_list is shown only as a note
            csv_fund = report_fund(row["Ownership Group"])
            status["Fund"] = None if same(r["Fund"], csv_fund) else (
                csv_fund or "(blank)", reason(r["Fund"], csv_fund) +
                (f"; property_list says {pl_fund}" if pl_fund and not same(pl_fund, csv_fund) else ""))
            where = {c: f"Loan CSV: {x}" for c, x in cfg["cols"].items()} | {
                "Stage": "Loan CSV: Loan Stage", "Fund": "Loan CSV: Ownership Group",
                "DSCR": "PDF NOI T 3 Annualized ÷ Loan CSV: Debt Service",
                "NOI T 3 Annualized": f"{noi_src}: NOI, last 3 months x4"}
            where["Property"] = where["Project"] = ("property_list: Property_ShortName" if pl_name
                                                   else "Loan CSV: Legal Entity")
            if pl_info:
                where |= {"State": "property_list: State", "Units": "property_list: Unit_Count"}
            for pdf_col, bad in status.items():
                if bad is not None:
                    mismatches.append({
                        "Section": section, "Page": r["_page"], "Property ID": pid, "Property": prop,
                        "Legal Entity": row["Legal Entity"], "Field": pdf_col,
                        "PDF value": clean_header(r[pdf_col]), "Should be": bad[0],
                        "Compared with": where.get(pdf_col, "Loan CSV"), "Why": bad[1],
                    })
            df.at[i, "_status"] = status

    # Loans in the CSV that should appear in 5.1/5.2/5.3 but don't
    stages = {str(s).lower() for df in pdf_tables.values() for s in df["_stage"].unique()}
    expected = csv[csv["_stage"].isin(stages) & (
        (csv["_stage"] != "active") | csv["Loan Type"].fillna("").str.strip().str.lower().isin(LOAN_TYPES))]
    not_in_pdf = expected[~expected.index.isin(matched_idx)][
        ["Project ID", "Legal Entity", "Loan Stage", "Loan Type", "Lender", "Maturity Date", "Debt Commitment"]]
    return pd.DataFrame(mismatches), pd.DataFrame(missing), not_in_pdf


RED, GREEN = "background-color: #f8c4c4; color: black", "background-color: #c8ecc8; color: black"


def styled(df):
    """PDF table with compared cells green (match) / red (mismatch, with the CSV value); missing rows all red."""
    show = df.drop(columns=["_page", "_status"]).rename(columns={"_stage": "Stage"})
    show = show.apply(lambda c: c.map(clean_header))
    for i, st_ in df["_status"].items():
        for c, bad in (st_.items() if isinstance(st_, dict) else []):
            if bad is not None:
                pdf_val = show.at[i, c] or "(blank)"
                # PDF already right (another source is wrong): don't say "X should be X"
                show.at[i, c] = f"{pdf_val} ({bad[1]})" if same(pdf_val, bad[0]) else                     f"{pdf_val} → should be {bad[0]} ({bad[1]})"

    def colors(row):
        st_ = df.at[row.name, "_status"]
        if st_ == "missing":
            return [RED] * len(row)
        return [(GREEN if st_[c] is None else RED) if isinstance(st_, dict) and c in st_ else "" for c in row.index]
    return show.style.apply(colors, axis=1)


def write_workbook(sheets):
    """[(sheet name, DataFrame or Styler)] -> xlsx bytes; header frozen, columns sized to fit."""
    buf, used = io.BytesIO(), set()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for name, data in sheets:
            name = re.sub(r"[\[\]:*?/\\]", "-", name)[:31]
            while name in used:  # Excel needs unique names of 31 chars or less
                name = name[:28] + f"~{len(used)}"
            used.add(name)
            data.to_excel(xw, sheet_name=name, index=False)
            ws = xw.sheets[name]
            ws.freeze_panes = "A2"
            for col in ws.columns:
                width = max(len(str(c.value or "")) for c in col)
                ws.column_dimensions[col[0].column_letter].width = min(max(width + 2, 8), 60)
    return buf.getvalue()


def to_excel(tables, sheets):
    return write_workbook([(n, styled(df)) for n, df in tables.items()] + list(sheets.items()))


RESULTS = {}  # tab name -> (tables, mismatches, lists); filled by show_results for "Download all results"
TAB_NAMES = {"report_compare_1_2": "1.2", "report_compare_2_1": "2.1", "report_compare_2x3x": "2.3 / 3.1",
             "report_compare_2_4": "2.4", "report_compare_5_1-5_3": "5.1–5.3"}


def all_results_excel():
    """One workbook: Summary, All mismatches (with a Tab column), then each tab's lists and colored tables."""
    summary, mism, rest = [], [], []
    for tab, (tables, mismatches, lists) in RESULTS.items():
        summary.append({"Tab": tab, "Field mismatches": len(mismatches)} | {t: len(d) for t, d in lists.items()})
        if len(mismatches):
            mism.append(mismatches.assign(Tab=tab)[["Tab"] + list(mismatches.columns)])
        rest += [(f"{tab} {t}", d) for t, d in lists.items() if len(d)]
        rest += [(n, styled(df)) for n, df in tables.items()]
    if mism:
        all_mism = pd.concat(mism, ignore_index=True)
        last = ["Field", "PDF value", "Should be", "Compared with", "Why"]  # identifying columns first
        all_mism = all_mism[[c for c in all_mism.columns if c not in last] + last]
    else:
        all_mism = pd.DataFrame({"Result": ["No mismatches"]})
    return write_workbook([("Summary", pd.DataFrame(summary).fillna("")), ("All mismatches", all_mism)] + rest)


@st.cache_data(ttl=3600, show_spinner=False)
def load_units():
    """HPPropertyID -> (APT, BTR, Total) from property_list. BTR = townhome + cottage + duplex units."""
    rows = sql_rows("gold_layer", "SELECT HPPropertyID, Apartment_Units, Townhome_Units, Cottage_Units, "
                                  "Duplex_Units, Unit_Count FROM ops.property_list WHERE Unit_Count IS NOT NULL")
    return None if rows is None else {
        str(r[0]).strip(): (r[1] or 0, (r[2] or 0) + (r[3] or 0) + (r[4] or 0), r[5]) for r in rows}


@st.cache_data(ttl=3600, show_spinner=False)
def load_move_in_sql(asof):
    """1.2 sources. Returns ({marketing name key: (PropertyName, Fund, Unit_Count, EntrataPropertyID)},
    {EntrataPropertyID: gross apps}, {EntrataPropertyID: leased fraction}), or None if the DB can't be reached."""
    props = sql_rows("gold_layer", "SELECT marketing_name, PropertyName, Fund, Unit_Count, EntrataPropertyID "
                                   "FROM ops.property_list WHERE marketing_name IS NOT NULL")
    apps = sql_rows("hpwh", "SELECT property_id, SUM(completed) FROM dev.box_score_lead_conversions "
                            "WHERE ExportDate <= ? GROUP BY property_id", asof)
    leased = sql_rows("hpwh", "SELECT property_id, [Leased_%] FROM dev.vw_box_score_metrics WHERE SNAPDate = ?", asof)
    if props is None or apps is None or leased is None:
        return None
    return ({name_key(r[0]): (r[1] or "", r[2] or "", "" if r[3] is None else str(r[3]), str(r[4] or "").strip())
             for r in props},
            {str(r[0]): int(r[1] or 0) for r in apps},
            {str(r[0]): float(r[1]) for r in leased if r[1] is not None})


def compare_move_in(df, sql, asof):
    """1.2 vs SQL: property_list (name, fund, units), box score (Gross Apps, Leased %).
    Columns after Leased % aren't checked (user's call)."""
    props, apps, leased = sql
    mismatches, missing = [], []
    df["_status"] = None
    for i, r in df.iterrows():
        prop = clean_header(r["Property"])
        if name_key(prop) not in props:
            missing.append({"Page": r["_page"], "Property": prop, "Project Name": clean_header(r["Project Name"])})
            df.at[i, "_status"] = "missing"
            continue
        name, fund, units, eid = props[name_key(prop)]
        expected = {"Project Name": (name, "property_list: PropertyName"), "Fund": (fund, "property_list: Fund"),
                    "Units": (units, "property_list: Unit_Count"),
                    "Gross Apps": (str(apps.get(eid, 0)), "hpwh.dev.box_score_lead_conversions: sum of completed"),
                    "Leased %": (f"{leased[eid] * 100:.1f}%" if eid in leased else "",
                                 "hpwh.dev.vw_box_score_metrics: Leased_%")}
        status = {}
        for c, (good, src) in expected.items():
            if same(r[c], good):
                status[c] = None
                continue
            why = reason(r[c], good, src)
            status[c] = (clean_header(good) or "(blank)", why)
            mismatches.append({"Page": r["_page"], "Property": prop, "Field": c, "PDF value": clean_header(r[c]),
                               "Should be": status[c][0], "Compared with": src, "Why": why})
        df.at[i, "_status"] = status
    return pd.DataFrame(mismatches), pd.DataFrame(missing)


def read_ldp(path):
    """LDP Dates export -> DataFrame indexed by Project #, dates as m/d/yyyy text."""
    raw = pd.read_excel(path, header=None, dtype=str)
    hdr = next(i for i, row in raw.iterrows() if "Project #" in [str(v).strip() for v in row])
    df = raw.iloc[hdr + 1:].copy()
    df.columns = [str(c).strip() for c in raw.iloc[hdr]]
    df = df[df["Project #"].notna()]
    df = df.set_index(df["Project #"].str.strip())

    def as_text(v):
        if pd.isna(v):
            return ""
        v = str(v)
        return pd.to_datetime(v).strftime("%m/%d/%Y") if re.match(r"\d{4}-\d\d-\d\d", v) else v
    return df.apply(lambda c: c.map(as_text))


def compare_dev(pdf_tables, ldp, units, asof):
    """2.3 / 3.1 vs LDP Dates (always right). APT/BTR/Total from property_list (LDP Dates has no units).
    Monthly columns follow the anchor date's month."""
    mismatches, missing = [], []
    for section, df in pdf_tables.items():
        cfg = DEV_SECTIONS[section]
        months = [c for c in df.columns if MONTH_COL.fullmatch(c)]
        df["_status"] = None
        for i, r in df.iterrows():
            pid, name = clean_header(r["Project ID"]), clean_header(r["Project Name"])
            if pid not in ldp.index:
                missing.append({"Section": section, "Page": r["_page"], "Project ID": pid, "Project Name": name})
                df.at[i, "_status"] = "missing"
                continue
            e = ldp.loc[pid]
            expected = {c: (e[x], f"LDP Dates: {x}") for c, x in cfg["cols"].items() if c in r}
            if "Contract Status" in r:
                # Closed once the contract land closing date has passed, as of the report date
                lc = pd.to_datetime(e["Contract Land Closing"]) if e["Contract Land Closing"] else None
                closed = lc is not None and asof is not None and lc.date() <= asof
                expected["Contract Status"] = ("Closed" if closed else "Under Contract",
                                               "LDP Dates: Contract Land Closing vs Data As of date")
            if units and pid in units:
                for c, v, col in zip(("APT", "BTR", "Total"), units[pid], (
                        "Apartment_Units", "Townhome_Units + Cottage_Units + Duplex_Units", "Unit_Count")):
                    expected[c] = (str(v), f"property_list: {col}")
            anchor = pd.to_datetime(e[cfg["anchor"]]) if e[cfg["anchor"]] else None
            for c in months:
                m = pd.to_datetime(c, format="%b %Y")
                in_month = anchor is not None and (anchor.year, anchor.month) == (m.year, m.month)
                expected[c] = (r["Total"] if in_month else "-", f"LDP Dates: {cfg['anchor']} month")
            status = {}
            for c, (good, src) in expected.items():
                if same(r[c], good):
                    status[c] = None
                    continue
                why = (f"Units go in the month of {cfg['anchor']} ({e[cfg['anchor']] or 'blank'})"
                       if src.endswith(" month") else reason(r[c], good, src))
                if c in ("APT", "BTR", "Total"):  # sources disagree on units; a person checks them by hand
                    why += ". Check Alinos, Pipeline History, property_list and predev to see which one is wrong"
                status[c] = (clean_header(good) or "(blank)", why)
                mismatches.append({"Section": section, "Page": r["_page"], "Project ID": pid,
                                   "Project Name": name, "Field": c, "PDF value": clean_header(r[c]),
                                   "Should be": status[c][0], "Compared with": src, "Why": why})
            df.at[i, "_status"] = status
    return pd.DataFrame(mismatches), pd.DataFrame(missing)


@st.cache_data(show_spinner=False)
def read_pipeline(path, mtime):
    """Pipeline History export -> (Latest Pipeline Info, GANTT snapshots); K Status / State trimmed."""
    latest = pd.read_excel(path, "Latest Pipeline Info", header=1)
    gantt = pd.read_excel(path, "GANTTs")
    gantt = gantt[gantt["Source"] != "Final"]  # stale May archive, not a live region file
    for d in (latest, gantt):
        d["K"] = d["K Status"].astype(str).str.strip()
        d["State"] = d["State"].astype(str).str.strip().str.upper()
    return latest, gantt[["Snapshot Date", "Source", "Project Name", "State", "Units", "K"]].copy()


def snapshot(gantt, when):
    """Each region's latest GANTT snapshot on or before `when`."""
    s = gantt[gantt["Snapshot Date"] <= when]
    return s[s["Snapshot Date"] == s.groupby("Source")["Snapshot Date"].transform("max")]


def count(n):
    return f"{n:,}" if n else "-"


def compare_land(tables, latest, gantt, asof):
    """2.1 vs Pipeline History. GANTT K Status PSA = Under Contract, LOI = PSA Negotiations."""
    mismatches, extra = [], []
    end = pd.Timestamp(asof)

    def check(table, status, c, pdf_val, good, src, row_label):
        if same(pdf_val, good):
            status[c] = None
            return
        why = reason(pdf_val, good, "Pipeline History")
        status[c] = (clean_header(good) or "(blank)", why)
        mismatches.append({"Table": table, "Row": row_label, "Field": c, "PDF value": clean_header(pdf_val),
                           "Should be": status[c][0], "Compared with": src, "Why": why})

    if LAND in tables:
        # only the as-of month is checked, so only it is shown (user's call)
        df = tables[LAND] = tables[LAND][["Metric", f"{end:%b %Y}", "_page"]].copy()
        df["_status"] = None
        for i, r in df.iterrows():
            metric, status = clean_header(r["Metric"]), {}
            for c in (c for c in df.columns if MONTH_COL.fullmatch(c)):
                m = pd.to_datetime(c, format="%b %Y")
                if (m.year, m.month) != (end.year, end.month):  # only the report's own month (user's call)
                    continue
                cutoff = min(m + pd.offsets.MonthEnd(0), end)
                snap = snapshot(gantt, cutoff)
                uc, neg = snap[snap["K"] == "PSA"], snap[snap["K"] == "LOI"]
                g = f"Pipeline History GANTTs {snap['Snapshot Date'].max():%m/%d/%Y}:"
                exp = {"Projects in Pipeline - Total": (len(uc) + len(neg), f"{g} count, K Status PSA + LOI"),
                       "Units in Pipeline - Total": (uc["Units"].sum() + neg["Units"].sum(),
                                                     f"{g} sum of Units, K Status PSA + LOI"),
                       "Projects in Pipeline - Under Contract": (len(uc), f"{g} count, K Status PSA"),
                       "Units in Pipeline - Under Contract": (uc["Units"].sum(), f"{g} sum of Units, K Status PSA"),
                       "Projects in Pipeline - PSA Negotiations": (len(neg), f"{g} count, K Status LOI"),
                       "Units in Pipeline - PSA Negotiations": (neg["Units"].sum(), f"{g} sum of Units, K Status LOI")}
                for label, col in (("LOIs Executed", "LOI"), ("PSAs Executed", "PSA")):
                    d = pd.to_datetime(latest[col], errors="coerce")
                    exp[label] = ((d.dt.to_period("M") == m.to_period("M")).sum(),
                                  f"Pipeline History Latest Pipeline Info: {col} dates in {c}")
                if metric in exp:
                    good, why_src = exp[metric]
                    check(LAND, status, c, r[c], count(int(good)), why_src, metric)
            df.at[i, "_status"] = status

    now = snapshot(gantt, end)
    stage = {name_key(n): k for n, k in zip(now["Project Name"], now["K"])}
    src = f"Pipeline History GANTTs {now['Snapshot Date'].max():%m/%d/%Y}"
    if LAND_STATES in tables:
        df = tables[LAND_STATES]
        df["_status"] = None
        for i, r in df.iterrows():
            st_ = clean_header(r["State"]).upper()
            rows = now if st_ == "TOTAL" else now[now["State"] == st_]
            status = {}
            for prefix, k in (("Under Contract", "PSA"), ("PSA Negotiations", "LOI")):
                g = rows[rows["K"] == k]
                scope = f"K Status {k}" + ("" if st_ == "TOTAL" else f", State {st_}")
                check(LAND_STATES, status, f"{prefix} Properties", r[f"{prefix} Properties"], str(len(g)),
                      f"{src}: count, {scope}", st_)
                check(LAND_STATES, status, f"{prefix} Units", r[f"{prefix} Units"], str(int(g["Units"].sum())),
                      f"{src}: sum of Units, {scope}", st_)
            df.at[i, "_status"] = status
        listed = {clean_header(v).upper() for v in df["State"]}
        for st_ in sorted(set(now[now["K"].isin(["PSA", "LOI"])]["State"]) - listed):
            extra.append({"Table": LAND_STATES, "Missing from PDF": st_})
    if LAND_LISTS in tables:
        df = tables[LAND_LISTS]
        df["_status"] = None
        cols = {"Projects in Pipeline - PSA Negotiations": "LOI", "Projects in Pipeline - Under Contract": "PSA"}
        word = {"LOI": "PSA Negotiations (LOI)", "PSA": "Under Contract (PSA)"}
        for i, r in df.iterrows():
            status = {}
            for c, k in cols.items():
                name = clean_header(r[c])
                if not name:
                    continue
                actual = stage.get(name_key(name))
                if actual == k:
                    status[c] = None
                    continue
                good = word.get(actual) or actual or "not in the GANTTs"
                status[c] = (good, f"Pipeline History has it as {good}")
                mismatches.append({"Table": LAND_LISTS, "Row": name, "Field": c, "PDF value": name,
                                   "Should be": good, "Compared with": f"{src}: K Status", "Why": status[c][1]})
            df.at[i, "_status"] = status
        for c, k in cols.items():
            shown = {name_key(v) for v in df[c] if clean_header(v)}
            for n in sorted(now[now["K"] == k]["Project Name"]):
                if name_key(n) not in shown:
                    extra.append({"Table": LAND_LISTS, "Missing from PDF": f"{n} ({c})"})
    return pd.DataFrame(mismatches), pd.DataFrame(extra)


def oz_fund(v):
    """Export fund -> report label ("OZ 1.0" -> "OZ I")."""
    v = str(v if pd.notna(v) else "").strip()
    m = re.fullmatch(r"OZ (\d)(?:\.0)?", v)
    return f"OZ {ROMAN[m[1]]}" if m else v


def compare_closings(df, latest, asof):
    """2.4 vs Pipeline History: active PSA/LOI deals whose Projected Land Closing is in the next 90 days.
    Earnest Money / Reimbursement come from Finance (not in the export); Needed To Close uses the PDF's own."""
    mismatches, missing, extra = [], [], []
    lat = latest[latest["Status"] == "Active"].copy()
    lat["pid"] = lat["Project #"].astype(str).str.strip()
    lat = lat.drop_duplicates("pid").set_index("pid")
    start = pd.Timestamp(asof)
    close = pd.to_datetime(lat["Projected Land Closing"], errors="coerce")
    window = lat[(close >= start) & (close <= start + pd.Timedelta(days=90)) & lat["K"].isin(["PSA", "LOI"])]
    df["_status"] = None
    totals = {"APT": 0, "BTR": 0, "Total": 0, "Needed To Close": 0.0}
    for i, r in df.iterrows():
        pid, name = clean_header(r["Project ID"]), clean_header(r["Project Name"])
        if name.upper() == "TOTAL":
            continue
        if pid not in lat.index:
            missing.append({"Page": r["_page"], "Project ID": pid, "Project Name": name})
            df.at[i, "_status"] = "missing"
            continue
        e = lat.loc[pid]
        d = pd.to_datetime(e["Projected Land Closing"], errors="coerce")
        units = [int(e[c]) if pd.notna(e[c]) else 0 for c in ("Total Apartments", "BTR", "Units")]
        for c, v in zip(("APT", "BTR", "Total"), units):
            totals[c] += v
        land = float(e["Land Purchase Price"]) if pd.notna(e["Land Purchase Price"]) else 0.0
        em, reimb = (norm(r[c]) for c in ("Earnest Money", "Potential Project Reimbursement"))
        need = land + (reimb if isinstance(reimb, float) else 0) - (em if isinstance(em, float) else 0)
        totals["Needed To Close"] += round(need)  # rows show whole dollars
        lp = "Pipeline History Latest Pipeline Info:"
        expected = {"Project Name": (e["Project Name"], f"{lp} Project Name"),
                    "Property Name": (e["Marketing Name"], f"{lp} Marketing Name"),
                    "APT": (count(units[0]), f"{lp} Total Apartments"),
                    "BTR": (count(units[1]), f"{lp} BTR"),
                    "Total": (count(units[2]), f"{lp} Units"),
                    "Projected Closing Date": (f"{d:%m/%d/%Y}" if pd.notna(d) else "", f"{lp} Projected Land Closing"),
                    "State": (e["State"], f"{lp} State"),
                    "Fund": (oz_fund(e["Fund"]), f"{lp} Fund"),
                    "Land Price": (f"${land:,.0f}", f"{lp} Land Purchase Price"),
                    "Needed To Close": (f"${need:,.0f}", f"{lp} Land Purchase Price + PDF Reimbursement "
                                                         "- PDF Earnest Money")}
        status = {}
        for c, (good, src) in expected.items():
            if same(r[c], good):
                status[c] = None
                continue
            why = reason(r[c], good, "Pipeline History")
            status[c] = (clean_header(good) or "(blank)", why)
            mismatches.append({"Page": r["_page"], "Project ID": pid, "Project Name": name, "Field": c,
                               "PDF value": clean_header(r[c]), "Should be": status[c][0], "Compared with": src,
                               "Why": why})
        df.at[i, "_status"] = status
    for i, r in df.iterrows():
        if clean_header(r["Project Name"]).upper() != "TOTAL":
            continue
        status = {}
        for c, v in totals.items():
            good = f"${v:,.0f}" if c == "Needed To Close" else count(v)
            if not clean_header(r[c]):
                continue
            if same(r[c], good):
                status[c] = None
            else:
                status[c] = (good, "Doesn't equal the sum of the rows")
                mismatches.append({"Page": r["_page"], "Project ID": "", "Project Name": "TOTAL", "Field": c,
                                   "PDF value": clean_header(r[c]), "Should be": good,
                                   "Compared with": f"Sum of the rows' {c} (source values)", "Why": status[c][1]})
        df.at[i, "_status"] = status
    shown = {clean_header(v) for v in df["Project ID"]}
    for pid, e in window.iterrows():
        if pid not in shown:
            extra.append({"Project #": pid, "Project Name": e["Project Name"],
                          "Projected Land Closing": f"{pd.to_datetime(e['Projected Land Closing']):%m/%d/%Y}"})
    return pd.DataFrame(mismatches), pd.DataFrame(missing), pd.DataFrame(extra)


CSS = ("<style>.rpt{overflow-x:auto}.rpt table{border-collapse:collapse;font-size:12px}"
       ".rpt th,.rpt td{border:1px solid #888;padding:4px 6px;vertical-align:top;min-width:60px}"
       ".rpt th{position:sticky;top:0;background:#333;color:#fff}</style>")


def show_results(tables, mismatches, lists, legend, file_stem):
    """Mismatch list, other lists, Excel download, then the full colored report."""
    st.subheader("Field mismatches")
    if len(mismatches):
        fields = st.multiselect("Filter fields", sorted(mismatches["Field"].unique()), key=f"f_{file_stem}")
        view = mismatches[mismatches["Field"].isin(fields)] if fields else mismatches
        st.dataframe(view, width="stretch", hide_index=True)
    else:
        st.success("Every compared field matches.")
    for title, df in lists.items():
        st.subheader(title)
        st.dataframe(df, width="stretch", hide_index=True)
    RESULTS[TAB_NAMES.get(file_stem, file_stem)] = (tables, mismatches, lists)
    st.download_button("Download Excel", to_excel(tables, {"Mismatches": mismatches} | {
        t[:31]: d for t, d in lists.items()}), file_name=f"{file_stem}_{datetime.now():%Y%m%d}.xlsx",
        key=f"dl_{file_stem}")
    st.divider()
    st.header("Full report")
    st.caption(legend)
    # plain HTML so long cells wrap instead of getting cut off
    for name, df in tables.items():
        st.subheader(name)
        st.markdown(CSS + f'<div class="rpt">{styled(df).hide(axis="index").to_html()}</div>',
                    unsafe_allow_html=True)


def saved_names(run_dir):
    """Original file names of the saved uploads, keyed by saved file name."""
    if (run_dir / "names.json").exists():
        return json.loads((run_dir / "names.json").read_text(encoding="utf-8"))
    if (run_dir / "names.txt").exists():  # results saved before the tabs existed
        pdf_name, csv_name = (run_dir / "names.txt").read_text(encoding="utf-8").splitlines()[:2]
        return {"report.pdf": pdf_name, "loans.csv": csv_name}
    return {}


st.set_page_config(page_title="Weekly Report Compare", layout="wide")
st.title("Weekly Executive Report Compare")
# bumping this key empties the uploaders after "Clear results"
st.session_state.setdefault("upload_key", 0)
k = st.session_state.upload_key
pdf_file = st.file_uploader("Weekly Executive Committee Report (PDF) — used by all tabs", type="pdf", key=f"pdf{k}")
top = st.container()  # saved-files bar + Clear button, shown above the tabs
tab_12, tab_21, tab_dev, tab_24, tab_5x = st.tabs(
    ["1.2 Compare", "2.1 Compare", "2.3 / 3.1 Compare", "2.4 Compare", "5.1–5.3 Compare"])
# 2.1 and 2.4 share the Pipeline History file; either tab's uploader saves it
pipe_file = (tab_21.file_uploader("Pipeline History export (Excel)", type="xlsx", key=f"pipe{k}")
             or tab_24.file_uploader("Pipeline History export (Excel), shared with 2.1", type="xlsx",
                                     key=f"pipe24{k}"))
csv_file = tab_5x.file_uploader("Loan Information Database (CSV)", type="csv", key=f"csv{k}")
ldp_file = tab_dev.file_uploader("LDP Dates export (Excel)", type="xlsx", key=f"ldp{k}")

# the result ID lives in the URL: refresh keeps it, a fresh window or "Clear results" drops it
rid = st.query_params.get("r")
rid = rid if rid and re.fullmatch(r"[0-9a-f]{12}", rid) else None
uploads = {"report.pdf": pdf_file, "loans.csv": csv_file, "ldp.xlsx": ldp_file, "pipeline.xlsx": pipe_file}
if any(uploads.values()):
    rid = rid or uuid.uuid4().hex[:12]
    run_dir = SAVE_DIR / rid
    run_dir.mkdir(parents=True, exist_ok=True)
    names = saved_names(run_dir)
    for fname, f in uploads.items():
        if f:
            (run_dir / fname).write_bytes(f.getvalue())
            names[fname] = f.name
    (run_dir / "names.json").write_text(json.dumps(names), encoding="utf-8")
    st.query_params["r"] = rid
run_dir = SAVE_DIR / rid if rid else None
names = saved_names(run_dir) if run_dir and run_dir.exists() else {}

tables, asof = {}, None
if names:
    info, btn = top.columns([5, 1])
    info.info("Saved files: " + ", ".join(f"**{n}**" for n in names.values()))
    if btn.button("Clear results", type="primary"):
        shutil.rmtree(run_dir, ignore_errors=True)
        st.query_params.clear()
        st.session_state.upload_key += 1
        st.rerun()
    if "report.pdf" in names:
        with top, st.spinner("Reading PDF..."):
            pdf_path = run_dir / "report.pdf"
            tables, asof = cached_read_pdf(str(pdf_path), pdf_path.stat().st_mtime)
        if asof:
            top.caption(f"Report data as of {asof:%m/%d/%Y}.")

with tab_12:
    if MOVE_IN not in tables:
        st.info("Upload the report PDF. This tab checks 1.2 against SQL only, so there's no second file.")
    else:
        sql = load_move_in_sql(asof) if asof else None
        if sql is None:
            st.warning("Couldn't reach the database or find the report's Data As of date, so 1.2 isn't checked.")
        else:
            t12 = {MOVE_IN: tables[MOVE_IN]}
            mismatches, missing = compare_move_in(t12[MOVE_IN], sql, asof)
            m = st.columns(3)
            m[0].metric("PDF property rows", len(t12[MOVE_IN]))
            m[1].metric("Field mismatches", len(mismatches))
            m[2].metric("PDF rows not in property_list", len(missing))
            show_results(t12, mismatches, {"In PDF, not found in property_list": missing},
                         "Green = matches SQL (Project Name, Fund, Units: property_list; Gross Apps: box score lead "
                         "conversions; Leased %: box score metrics on the Data As of date). Red = doesn't match "
                         "(shows what it should be and why). No color = not checked (every column after Leased %).",
                         "report_compare_1_2")

with tab_21:
    t21 = {n: tables[n] for n in (LAND, LAND_LISTS, LAND_STATES) if n in tables}
    if not (t21 and "pipeline.xlsx" in names and asof):
        st.info("Upload the report PDF and the Pipeline History export.")
    else:
        with st.spinner("Reading Pipeline History..."):
            path = run_dir / "pipeline.xlsx"
            latest, gantt = read_pipeline(str(path), path.stat().st_mtime)
        mismatches, extra = compare_land(t21, latest, gantt, asof)
        m = st.columns(2)
        m[0].metric("Field mismatches", len(mismatches))
        m[1].metric("In Pipeline History, missing from PDF", len(extra))
        show_results(t21, mismatches, {"In Pipeline History, missing from PDF": extra},
                     f"Only the {asof:%b %Y} column is checked (the report's Data As of month). Green = matches Pipeline "
                     "History (pipeline counts / units / project lists: each region's latest GANTT snapshot up to the "
                     "Data As of date; PSA = Under Contract, LOI = PSA Negotiations; LOIs / PSAs Executed: LOI / PSA "
                     "dates in Latest Pipeline Info). Red = doesn't match. No color = not checked (earlier months, "
                     "Prospective, LOIs Issued).", "report_compare_2_1")

with tab_24:
    if CLOSINGS not in tables or "pipeline.xlsx" not in names or not asof:
        st.info("Upload the report PDF and the Pipeline History export (here or on the 2.1 tab).")
    else:
        with st.spinner("Reading Pipeline History..."):
            path = run_dir / "pipeline.xlsx"
            latest, _ = read_pipeline(str(path), path.stat().st_mtime)
        t24 = {CLOSINGS: tables[CLOSINGS].copy()}
        mismatches, missing, extra = compare_closings(t24[CLOSINGS], latest, asof)
        m = st.columns(3)
        m[0].metric("Field mismatches", len(mismatches))
        m[1].metric("PDF rows not in Pipeline History", len(missing))
        m[2].metric("Closing in 90 days, missing from PDF", len(extra))
        show_results(t24, mismatches, {"In PDF, not found in Pipeline History": missing,
                                       "Closing in the next 90 days, missing from PDF": extra},
                     "Green = matches Pipeline History (Latest Pipeline Info; APT = Total Apartments, Total = Units, "
                     "Property Name = Marketing Name, Land Price = Land Purchase Price). Needed To Close = Land Price "
                     "+ the PDF's Reimbursement - the PDF's Earnest Money. Red = doesn't match. No color = not "
                     "checked (Earnest Money, Reimbursement: from Finance, not in the export).", "report_compare_2_4")

with tab_5x:
    t5 = {n: df for n, df in tables.items() if n in SECTIONS}
    if not (t5 and "loans.csv" in names):
        st.info("Upload the report PDF and the Loan Information Database CSV.")
    else:
        csv = pd.read_csv(run_dir / "loans.csv", dtype=str)
        props = load_property_list()
        noi = load_noi(*t3_window(asof)) if asof else None
        if props is None or noi is None:
            st.warning("Couldn't reach the database or find the report's Data As of date, "
                       "so property names / NOI may not be checked.")
        if asof:
            start, end = t3_window(asof)
            st.caption(f"NOI T3 is checked against Prophix {start:%m/%d/%Y} to {end:%m/%d/%Y}, x4.")
        mismatches, missing, not_in_pdf = compare(t5, csv, props, noi)
        m = st.columns(4)
        m[0].metric("PDF loan rows", sum(len(t) for t in t5.values()))
        m[1].metric("Field mismatches", len(mismatches))
        m[2].metric("PDF rows not in CSV", len(missing))
        m[3].metric("CSV loans not in PDF", len(not_in_pdf))
        with st.expander("Not checked yet (need SQL source)"):
            for s_name, cfg in SECTIONS.items():
                if cfg["sql"]:
                    st.write(f"**{s_name}**: {', '.join(cfg['sql'])}")
        show_results(t5, mismatches, {"In PDF, not found in CSV": missing, "In CSV, missing from PDF": not_in_pdf},
                     "Green = matches the CSV (names, State, Units: property_list; NOI: Prophix). Red = doesn't "
                     "match (shows what it should be and why); a fully red row wasn't found in the CSV. "
                     "No color = not checked.", "report_compare_5_1-5_3")

with tab_dev:
    td = {n: df for n, df in tables.items() if n in DEV_SECTIONS}
    if not (td and "ldp.xlsx" in names):
        st.info("Upload the report PDF and the LDP Dates export.")
    else:
        ldp = read_ldp(run_dir / "ldp.xlsx")
        units = load_units()
        if units is None:
            st.warning("Couldn't reach the database, so APT / BTR / Total units aren't checked.")
        mismatches, missing = compare_dev(td, ldp, units, asof)
        m = st.columns(3)
        m[0].metric("PDF project rows", sum(len(t) for t in td.values()))
        m[1].metric("Field mismatches", len(mismatches))
        m[2].metric("PDF rows not in LDP Dates", len(missing))
        show_results(td, mismatches, {"In PDF, not found in LDP Dates": missing},
                     "Green = matches LDP Dates (APT / BTR / Total: property_list; monthly columns: units belong in the month "
                     "of the SIG / Vertical Start date). Red = doesn't match (shows what it should be and why); "
                     "a fully red row wasn't found in LDP Dates. No color = not checked (Project / Property Name).",
                     "report_compare_2x3x")

# filled after every tab has run, but shown at the top (the container sits above the tabs)
if RESULTS:
    top.download_button("Download all results (Excel)", all_results_excel(), type="primary",
                        file_name=f"report_compare_all_{asof:%Y%m%d}.xlsx" if asof else "report_compare_all.xlsx",
                        key="dl_all")
