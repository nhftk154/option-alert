"""Entrypoint for eod_report.yml. No-ops on weekends/holidays (checked here,
not via cron) so the schedule YAML can stay a simple weekday cron.

Started two ways: by the scan loop the moment it finishes at the close
(scan.yml dispatches this workflow), and by eod_report.yml's own cron as a
backup - GitHub dropped that cron entirely on Dec 14 2026. Each New York day
is sent once (Reports tab); pass --force to send it again."""

import logging
import sys
from datetime import date, datetime, time, timedelta, timezone

from .email_report import (
    build_charts,
    build_summary,
    compose_email,
    fetch_today_history,
    fetch_today_positions,
    prepare_positions,
    scan_coverage_note,
    send_email,
)
from .market_hours import NY_TZ, nyse_session
from .sheets_client import mark_report_sent, open_spreadsheet, report_already_sent

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def report_day(now_utc: datetime) -> date:
    """The New York trading day this run reports on. GitHub's cron was
    measured firing the 21:30 UTC schedule hours late, sometimes past New York
    midnight - before the next open, that still means the day just ended."""
    now_ny = now_utc.astimezone(NY_TZ)
    if now_ny.time() < time(9, 30):
        return now_ny.date() - timedelta(days=1)
    return now_ny.date()


def main() -> int:
    return run(datetime.now(timezone.utc), force="--force" in sys.argv[1:])


def run(now: datetime, force: bool = False) -> int:
    day = report_day(now)
    # Noon New York time on that day, just to look up its session.
    session = nyse_session(datetime.combine(day, time(12, 0), tzinfo=NY_TZ))
    if session is None:
        logger.info("%s was not a trading day - skipping EOD report", day)
        return 0
    close_ts = session[1]
    # The backup cron fired 18h late on Dec 15 2026, mid-session, and sent a
    # partial report for a day still trading. Only report a day once it closed.
    if now < close_ts and not force:
        logger.info("NYSE still open on %s (closes %s) - skipping EOD report", day, close_ts.isoformat())
        return 0

    spreadsheet = open_spreadsheet()
    if not force and report_already_sent(spreadsheet, day, close_ts):
        logger.info("EOD report for %s was already sent - skipping (use --force to resend)", day)
        return 0
    positions = prepare_positions(fetch_today_positions(spreadsheet, day))
    history = fetch_today_history(spreadsheet, day)
    equity_volume = history[history["kind"] == "EQUITY_VOLUME"] if not history.empty else history
    summary = build_summary(positions, equity_volume)
    charts = build_charts(positions)
    scan_note = scan_coverage_note(history)
    if scan_note:
        logger.warning("scan coverage problem for %s: %s", day, scan_note)
    msg = compose_email(day, positions, equity_volume, summary, charts, scan_note=scan_note)
    send_email(msg)
    mark_report_sent(spreadsheet, day, now, summary["total"])
    logger.info("EOD report for %s sent: %d positions", day, summary["total"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
