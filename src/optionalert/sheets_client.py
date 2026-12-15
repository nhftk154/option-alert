"""Thin gspread wrapper around the worksheets: History (permanent alert
log), Positions (large-position log) and Cooldown (transient per-ticker last-alert-time state)."""

import json
import os

from .config import CONFIG


def get_gspread_client():
    import gspread
    from google.oauth2.service_account import Credentials

    info = json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"])
    scopes = ["https://www.googleapis.com/auth/spreadsheets"]
    creds = Credentials.from_service_account_info(info, scopes=scopes)
    return gspread.authorize(creds)


def open_spreadsheet():
    client = get_gspread_client()
    return client.open_by_key(os.environ["GOOGLE_SHEET_ID"])


def get_or_create_worksheet(spreadsheet, name: str, header: tuple):
    try:
        ws = spreadsheet.worksheet(name)
    except Exception:
        ws = spreadsheet.add_worksheet(title=name, rows=1000, cols=len(header))
        ws.append_row(list(header))
        return ws

    if not ws.row_values(1):
        ws.append_row(list(header))
    return ws


def append_history_rows(spreadsheet, rows: list[list]) -> None:
    if not rows:
        return
    ws = get_or_create_worksheet(spreadsheet, CONFIG.sheets.history_tab, CONFIG.sheets.history_header)
    ws.append_rows(rows, value_input_option="RAW")


def report_already_sent(spreadsheet, day, not_before) -> bool:
    """True if `day`'s report went out at or after `not_before` (that day's
    close). A send from before the close was a partial, mid-session report and
    doesn't count - the full one must still go out."""
    from datetime import datetime

    ws = get_or_create_worksheet(spreadsheet, CONFIG.sheets.reports_tab, CONFIG.sheets.reports_header)
    days, sent = ws.col_values(1)[1:], ws.col_values(2)[1:]
    for d, s in zip(days, sent):
        if d != day.isoformat():
            continue
        try:
            if datetime.fromisoformat(s) >= not_before:
                return True
        except ValueError:
            continue
    return False


def mark_report_sent(spreadsheet, day, sent_utc, positions: int) -> None:
    ws = get_or_create_worksheet(spreadsheet, CONFIG.sheets.reports_tab, CONFIG.sheets.reports_header)
    ws.append_row([day.isoformat(), sent_utc.isoformat(), positions], value_input_option="RAW")


def append_position_rows(spreadsheet, rows: list[list]) -> None:
    if not rows:
        return
    ws = get_or_create_worksheet(spreadsheet, CONFIG.sheets.positions_tab, CONFIG.sheets.positions_header)
    ws.append_rows(rows, value_input_option="RAW")
