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
