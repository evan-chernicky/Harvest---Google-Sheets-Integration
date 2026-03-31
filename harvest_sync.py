#!/usr/bin/env python3
"""
Harvest → Google Sheets Sync
Pulls time entries for a specific client from Harvest and writes them
to a Google Sheet — one tab per month, grouped by project then date.
"""

import os
import json
import logging
from datetime import datetime, date
from collections import defaultdict
from calendar import monthrange

import requests
from google.oauth2.service_account import Credentials
import gspread

# ── Config ────────────────────────────────────────────────────────────────────
CONFIG_FILE = os.path.join(os.path.dirname(__file__), "config.json")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(os.path.dirname(__file__), "sync.log")),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger(__name__)


def load_config():
    with open(CONFIG_FILE) as f:
        return json.load(f)


# ── Harvest API ───────────────────────────────────────────────────────────────
def get_harvest_entries(cfg, year: int, month: int) -> list[dict]:
    """Fetch all time entries for the configured client in a given month."""
    first_day = date(year, month, 1)
    last_day = date(year, month, monthrange(year, month)[1])

    headers = {
        "Authorization": f"Bearer {cfg['harvest_token']}",
        "Harvest-Account-Id": cfg["harvest_account_id"],
        "User-Agent": "HarvestSheetsSync/1.0",
    }

    entries = []
    url = "https://api.harvestapp.com/v2/time_entries"
    params = {
        "client_id": cfg["harvest_client_id"],
        "from": first_day.isoformat(),
        "to": last_day.isoformat(),
        "per_page": 100,
        "page": 1,
    }

    while True:
        resp = requests.get(url, headers=headers, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        entries.extend(data.get("time_entries", []))
        if data.get("next_page") is None:
            break
        params["page"] += 1

    log.info(f"Fetched {len(entries)} entries from Harvest for {year}-{month:02d}")
    return entries


# ── Data Transformation ───────────────────────────────────────────────────────
def group_entries(entries: list[dict]) -> dict:
    """
    Returns:
        {
          project_name: [
            { date, task, notes, hours },
            ...
          ]
        }
    Sorted within each project by date ascending.
    """
    grouped = defaultdict(list)
    for e in entries:
        project = e.get("project", {}).get("name", "Unknown Project")
        task = e.get("task", {}).get("name", "")
        entry_date = datetime.strptime(e["spent_date"], "%Y-%m-%d").date()
        hours = round(float(e.get("hours", 0)), 2)
        notes = (e.get("notes") or "").strip()
        grouped[project].append(
            {"date": entry_date, "task": task, "notes": notes, "hours": hours}
        )

    for project in grouped:
        grouped[project].sort(key=lambda x: x["date"])

    return dict(sorted(grouped.items()))


# ── Google Sheets ─────────────────────────────────────────────────────────────
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# Colour palette (RGB hex, no #)
C_HEADER_BG = "1F3864"   # dark navy
C_HEADER_FG = "FFFFFF"
C_PROJECT_BG = "2E75B6"  # medium blue
C_PROJECT_FG = "FFFFFF"
C_SUBTOTAL_BG = "D6E4F0" # light blue
C_SUMMARY_BG  = "1F3864"
C_SUMMARY_FG  = "FFFFFF"
C_ALT_ROW     = "EBF3FB"
C_BORDER      = "AEC6CF"


def _fmt(ws, cell_range: str, **kwargs):
    """Apply formatting via gspread batch_format."""
    fmt = {}
    if "bold" in kwargs:
        fmt.setdefault("textFormat", {})["bold"] = kwargs["bold"]
    if "fg" in kwargs:
        fmt.setdefault("textFormat", {})["foregroundColorStyle"] = {
            "rgbColor": _hex_to_rgb(kwargs["fg"])
        }
    if "bg" in kwargs:
        fmt["backgroundColorStyle"] = {"rgbColor": _hex_to_rgb(kwargs["bg"])}
    if "halign" in kwargs:
        fmt["horizontalAlignment"] = kwargs["halign"].upper()
    if "valign" in kwargs:
        fmt["verticalAlignment"] = kwargs["valign"].upper()
    if "wrap" in kwargs:
        fmt["wrapStrategy"] = "WRAP" if kwargs["wrap"] else "CLIP"
    if fmt:
        ws.format(cell_range, fmt)


def _hex_to_rgb(h: str) -> dict:
    h = h.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return {"red": r / 255, "green": g / 255, "blue": b / 255}


def get_or_create_sheet(gc, spreadsheet_id: str, tab_name: str):
    """Return the worksheet, creating it if it doesn't exist."""
    ss = gc.open_by_key(spreadsheet_id)
    try:
        ws = ss.worksheet(tab_name)
        ws.clear()
        log.info(f"Cleared existing sheet: {tab_name}")
    except gspread.WorksheetNotFound:
        ws = ss.add_worksheet(title=tab_name, rows=500, cols=6)
        log.info(f"Created new sheet: {tab_name}")
    return ws


def write_month_sheet(ws, grouped: dict, cfg: dict, year: int, month: int):
    """Write all time data + summary to a worksheet."""
    hourly_rate = float(cfg["hourly_rate"])
    client_name = cfg.get("client_name", "Client")
    month_label = datetime(year, month, 1).strftime("%B %Y")

    all_rows = []   # (row_data, row_type)

    # ── Title row
    all_rows.append((
        [f"Time Report — {client_name} — {month_label}", "", "", "", "", ""],
        "title",
    ))
    # ── Column headers
    all_rows.append((["Date", "Project", "Task", "Notes", "Hours", "Cost"], "col_header"))

    project_subtotal_rows = []   # track row indices of subtotals for summary formula

    for project, entries in grouped.items():
        # Project header row
        all_rows.append(([project, "", "", "", "", ""], "project_header"))

        project_start_data_row = len(all_rows) + 1  # 1-indexed sheet row

        for i, e in enumerate(entries):
            row_type = "alt" if i % 2 == 1 else "data"
            all_rows.append((
                [
                    e["date"].strftime("%Y-%m-%d"),
                    project,
                    e["task"],
                    e["notes"],
                    e["hours"],
                    "",  # cost formula written separately
                ],
                row_type,
            ))

        project_end_data_row = len(all_rows)  # 1-indexed

        # Subtotal row
        all_rows.append((
            [
                "",
                f"{project} — Subtotal",
                "",
                "",
                f"=SUM(E{project_start_data_row}:E{project_end_data_row})",
                f"=E{len(all_rows)+1}*{hourly_rate}",
            ],
            "subtotal",
        ))
        project_subtotal_rows.append(len(all_rows))

    # ── Blank spacer
    all_rows.append((["", "", "", "", "", ""], "spacer"))

    # ── Monthly summary header
    all_rows.append((["MONTHLY SUMMARY", "", "", "", "", ""], "summary_header"))
    all_rows.append((["", "Metric", "", "", "Value", ""], "col_header"))

    # Build TOTAL HOURS formula from subtotal rows
    subtotal_cells = "+".join(f"E{r}" for r in project_subtotal_rows)
    total_hours_formula = f"={subtotal_cells}" if subtotal_cells else "=0"
    total_cost_formula = f"={total_hours_formula.lstrip('=')}*{hourly_rate}"

    all_rows.append((["", "Hourly Rate", "", "", f"${hourly_rate:,.2f}", ""], "summary_data"))
    all_rows.append((["", "Total Hours", "", "", total_hours_formula, ""], "summary_data"))
    all_rows.append((["", "Total Cost", "", "", f"={total_hours_formula.lstrip('=')}*{hourly_rate}", ""], "summary_data_bold"))

    # ── Write everything in one batch update
    values = [r[0] for r in all_rows]
    ws.update(values=values, range_name="A1")

    # ── Write cost formulas for data rows (column F)
    cost_updates = []
    for idx, (row_data, row_type) in enumerate(all_rows):
        sheet_row = idx + 1
        if row_type in ("data", "alt"):
            cost_updates.append({
                "range": f"F{sheet_row}",
                "values": [[f"=E{sheet_row}*{hourly_rate}"]],
            })
    if cost_updates:
        ws.batch_update(cost_updates)

    # ── Formatting ────────────────────────────────────────────────────────────
    # Title
    ws.merge_cells("A1:F1")
    _fmt(ws, "A1:F1", bold=True, fg=C_HEADER_FG, bg=C_HEADER_BG, halign="center")

    # Column headers row
    _fmt(ws, "A2:F2", bold=True, fg=C_HEADER_FG, bg=C_HEADER_BG, halign="center")

    # Per-row styling
    for idx, (_, row_type) in enumerate(all_rows):
        sheet_row = idx + 1
        rng = f"A{sheet_row}:F{sheet_row}"
        if row_type == "project_header":
            ws.merge_cells(f"A{sheet_row}:F{sheet_row}")
            _fmt(ws, rng, bold=True, fg=C_PROJECT_FG, bg=C_PROJECT_BG)
        elif row_type == "subtotal":
            _fmt(ws, rng, bold=True, bg=C_SUBTOTAL_BG)
        elif row_type == "alt":
            _fmt(ws, rng, bg=C_ALT_ROW)
        elif row_type == "summary_header":
            ws.merge_cells(f"A{sheet_row}:F{sheet_row}")
            _fmt(ws, rng, bold=True, fg=C_SUMMARY_FG, bg=C_SUMMARY_BG, halign="center")
        elif row_type == "summary_data_bold":
            _fmt(ws, rng, bold=True)

    # Number formats for Hours (col E) and Cost (col F)
    ws.format("E3:E500", {"numberFormat": {"type": "NUMBER", "pattern": "0.00"}})
    ws.format("F3:F500", {"numberFormat": {"type": "CURRENCY", "pattern": '"$"#,##0.00'}})

    # Column widths (approximate via resize)
    set_col_widths(ws, {1: 110, 2: 180, 3: 150, 4: 260, 5: 80, 6: 100})

    log.info(f"Sheet '{ws.title}' written with {len(grouped)} project(s)")


def set_col_widths(ws, widths: dict):
    """widths = {col_index_1based: pixel_width}"""
    requests_body = []
    for col, px in widths.items():
        requests_body.append({
            "updateDimensionProperties": {
                "range": {
                    "sheetId": ws.id,
                    "dimension": "COLUMNS",
                    "startIndex": col - 1,
                    "endIndex": col,
                },
                "properties": {"pixelSize": px},
                "fields": "pixelSize",
            }
        })
    if requests_body:
        ws.spreadsheet.batch_update({"requests": requests_body})


# ── Entrypoint ────────────────────────────────────────────────────────────────
def sync(year: int = None, month: int = None):
    cfg = load_config()

    today = date.today()
    year = year or today.year
    month = month or today.month

    tab_name = datetime(year, month, 1).strftime("%B %Y")
    log.info(f"Starting sync for {tab_name}")

    # Auth
    creds = Credentials.from_service_account_file(
        cfg["google_service_account_json"], scopes=SCOPES
    )
    gc = gspread.authorize(creds)

    # Harvest
    entries = get_harvest_entries(cfg, year, month)
    grouped = group_entries(entries)

    if not grouped:
        log.warning("No entries found — sheet will not be created/updated.")
        return

    # Sheets
    ws = get_or_create_sheet(gc, cfg["google_spreadsheet_id"], tab_name)
    write_month_sheet(ws, grouped, cfg, year, month)
    log.info("Sync complete ✓")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Sync Harvest time entries to Google Sheets")
    parser.add_argument("--year", type=int, default=None, help="Year (default: current)")
    parser.add_argument("--month", type=int, default=None, help="Month 1-12 (default: current)")
    args = parser.parse_args()

    sync(year=args.year, month=args.month)
