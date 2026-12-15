"""The scanner waits for the open however early it starts (GitHub's cron
fired 15-18h late in Dec 2026, so every run of Dec 7-11 exited as "too
early" or "already closed"), and the EOD report says so when no scan ran,
instead of a silent "0 positions"."""
from datetime import date, datetime, timedelta, timezone

import pandas as pd

from optionalert import run_scan
from optionalert.email_report import compose_email, scan_coverage_note

OPEN = datetime(2026, 12, 14, 14, 30, tzinfo=timezone.utc)   # Mon 09:30 NY
CLOSE = datetime(2026, 12, 14, 21, 0, tzinfo=timezone.utc)   # Mon 16:00 NY


class _Clock:
    def __init__(self, start):
        self.now = start

    def install(self, monkeypatch):
        clock = self

        class FakeDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return clock.now

        monkeypatch.setattr(run_scan, "datetime", FakeDatetime)
        monkeypatch.setattr(run_scan, "_sleep_until", lambda ts: setattr(clock, "now", max(clock.now, ts)))
        monkeypatch.setattr(run_scan, "nyse_session", lambda ts: (OPEN, CLOSE))


def test_loop_started_9h_before_open_waits_then_hands_off(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    clock = _Clock(OPEN - timedelta(hours=8, minutes=45))   # like the Dec 11 05:44Z run
    clock.install(monkeypatch)
    monkeypatch.setattr(run_scan, "get_universe", lambda: (_ for _ in ()).throw(AssertionError("must not scan yet")))

    assert run_scan.run_loop(dry_run=True) == 0
    assert clock.now == OPEN - timedelta(hours=8, minutes=45) + run_scan.LOOP_MAX_RUNTIME
    assert (tmp_path / run_scan.HANDOFF_MARKER).exists()


def test_loop_started_3h_before_open_scans_until_close(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    clock = _Clock(OPEN - timedelta(hours=3))
    clock.install(monkeypatch)
    cycles = []
    monkeypatch.setattr(run_scan, "get_universe", lambda: ["AAPL"])
    monkeypatch.setattr(run_scan, "_open_sheets", lambda: (None, {}))
    monkeypatch.setattr(run_scan, "_batch_for", lambda now, override, universe: universe)
    monkeypatch.setattr(run_scan, "run_cycle", lambda now, *a: cycles.append(now))

    assert run_scan.run_loop(dry_run=True) == 0
    assert cycles and cycles[0] == OPEN
    # started 3h early: the 5h40m runtime limit ends the loop mid-session -> handoff
    assert (tmp_path / run_scan.HANDOFF_MARKER).exists()


def test_scan_cycle_row_matches_history_header():
    from optionalert.config import CONFIG

    row = run_scan.scan_cycle_row(OPEN, 50, 52)
    assert len(row) == len(CONFIG.sheets.history_header)
    assert row[3] == run_scan.SCAN_CYCLE_KIND


def _history(*rows):
    from optionalert.config import CONFIG

    return pd.DataFrame([list(r) for r in rows], columns=list(CONFIG.sheets.history_header))


def test_coverage_note_when_scanner_never_ran():
    assert "לא רץ" in scan_coverage_note(pd.DataFrame())
    vol_only = _history([OPEN.isoformat(), "AAPL", "equity", "EQUITY_VOLUME", "", "", "", "", "", "", "1"])
    assert "לא רץ" in scan_coverage_note(vol_only)


def test_coverage_note_when_every_cycle_failed_and_none_when_ok():
    failed = _history(run_scan.scan_cycle_row(OPEN, 0, 52))
    assert "Yahoo" in scan_coverage_note(failed)
    ok = _history(run_scan.scan_cycle_row(OPEN, 0, 52), run_scan.scan_cycle_row(OPEN, 51, 52))
    assert scan_coverage_note(ok) is None


def test_email_shows_warning_instead_of_quiet_day(monkeypatch):
    monkeypatch.setenv("EMAIL_ADDRESS", "a@example.com")
    from optionalert.email_report import build_summary

    summary = build_summary(pd.DataFrame(), pd.DataFrame())
    note = scan_coverage_note(pd.DataFrame())
    msg = compose_email(date(2026, 12, 14), pd.DataFrame(), pd.DataFrame(), summary, [], scan_note=note)
    body = msg.get_body(("html",)).get_content()
    assert "הסורק לא רץ" in body
    assert "לא נמצאו היום פוזיציות" not in body


def test_loop_reaching_the_close_requests_the_eod_report(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    clock = _Clock(CLOSE - timedelta(hours=2))
    clock.install(monkeypatch)
    monkeypatch.setattr(run_scan, "get_universe", lambda: ["AAPL"])
    monkeypatch.setattr(run_scan, "_open_sheets", lambda: (None, {}))
    monkeypatch.setattr(run_scan, "_batch_for", lambda now, override, universe: universe)
    monkeypatch.setattr(run_scan, "run_cycle", lambda now, *a: None)

    assert run_scan.run_loop(dry_run=True) == 0
    assert (tmp_path / run_scan.EOD_REPORT_MARKER).exists()
    assert not (tmp_path / run_scan.HANDOFF_MARKER).exists()


def test_loop_stopping_on_runtime_limit_does_not_request_the_report(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    clock = _Clock(OPEN - timedelta(hours=3))
    clock.install(monkeypatch)
    monkeypatch.setattr(run_scan, "get_universe", lambda: ["AAPL"])
    monkeypatch.setattr(run_scan, "_open_sheets", lambda: (None, {}))
    monkeypatch.setattr(run_scan, "_batch_for", lambda now, override, universe: universe)
    monkeypatch.setattr(run_scan, "run_cycle", lambda now, *a: None)

    run_scan.run_loop(dry_run=True)
    assert not (tmp_path / run_scan.EOD_REPORT_MARKER).exists()


class _FakeSheet:
    def __init__(self):
        self.tabs = {}

    def worksheet(self, name):
        if name not in self.tabs:
            raise KeyError(name)
        return self.tabs[name]

    def add_worksheet(self, title, rows, cols):
        self.tabs[title] = _FakeTab()
        return self.tabs[title]


class _FakeTab:
    def __init__(self):
        self.rows = []

    def append_row(self, row, value_input_option=None):
        self.rows.append([str(v) for v in row])

    def row_values(self, i):
        return self.rows[i - 1] if len(self.rows) >= i else []

    def col_values(self, i):
        return [r[i - 1] for r in self.rows]


def _eod_with_fake_sheet(monkeypatch):
    from optionalert import run_eod_report as eod

    sheet = _FakeSheet()
    sent = []
    monkeypatch.setattr(eod, "nyse_session", lambda ts: (OPEN, CLOSE))
    monkeypatch.setattr(eod, "open_spreadsheet", lambda: sheet)
    monkeypatch.setattr(eod, "fetch_today_positions", lambda s, d: pd.DataFrame())
    monkeypatch.setattr(eod, "fetch_today_history", lambda s, d: pd.DataFrame())
    monkeypatch.setattr(eod, "build_charts", lambda p: [])
    monkeypatch.setattr(eod, "compose_email", lambda *a, **k: "msg")
    monkeypatch.setattr(eod, "send_email", sent.append)
    return eod, sent


def test_report_is_sent_once_per_day(monkeypatch):
    eod, sent = _eod_with_fake_sheet(monkeypatch)
    after_close = CLOSE + timedelta(minutes=1)
    assert eod.run(after_close) == 0 and eod.run(after_close + timedelta(hours=8)) == 0
    assert len(sent) == 1
    eod.run(after_close, force=True)
    assert len(sent) == 2


def test_late_cron_mid_session_sends_nothing(monkeypatch):
    # Dec 15 2026: the 21:30 UTC cron of Dec 14 fired at 15:33 UTC, mid-session.
    eod, sent = _eod_with_fake_sheet(monkeypatch)
    assert eod.run(OPEN + timedelta(hours=1)) == 0
    assert sent == []


def test_partial_report_sent_before_the_close_does_not_block_the_full_one(monkeypatch):
    eod, sent = _eod_with_fake_sheet(monkeypatch)
    eod.run(OPEN + timedelta(hours=1), force=True)          # partial, before the close
    eod.run(CLOSE + timedelta(seconds=30))                    # full report at the close
    eod.run(CLOSE + timedelta(hours=2))                       # backup cron: already sent
    assert len(sent) == 2
