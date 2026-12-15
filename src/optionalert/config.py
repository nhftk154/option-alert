"""Central configuration. Every threshold/weight/schedule constant lives here —
no other module should hardcode a number that a user might want to retune."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ScoringWeights:
    vol_oi: float = 0.40
    iv_spike: float = 0.35
    block_sweep: float = 0.25


@dataclass(frozen=True)
class Thresholds:
    min_notional_usd: float = 500_000
    max_dte: int = 45
    # Contracts expiring today (dte=0) are excluded from scoring: Open Interest
    # only updates once per day (previous close) while volume accrues live
    # intraday, so same-day contracts show routinely inflated vol/oi ratios
    # (measured: 20x-40x on ordinary 0DTE trading, not real anomalies).
    min_dte: int = 1
    # Contracts below this Open Interest are excluded entirely, not just
    # floored to 1. Measured live: yfinance reports OI=0/1 for illiquid far
    # ITM/OTM strikes on essentially every chain, each with its own noisy IV
    # quote; score_option_chain() keeps the single highest-scoring contract
    # per ticker, so out of 100+ strikes in a chain, one of these near-zero-OI
    # junk quotes was *always* winning and saturating both the vol/oi and IV
    # subscores - producing near-universal 90-100 scores regardless of any
    # cap tuning. A floor removes the degenerate low-OI denominator instead
    # of just capping its effect.
    min_open_interest: float = 50
    # Score (0-100) above which a Telegram alert fires. Start at 70; the plan is
    # to retune this after ~1 week of live data once the History sheet has a
    # score distribution to look at.
    alert_score_threshold: float = 70
    # Score above which the alert gets the "extreme" red emoji instead of yellow.
    severity_extreme: float = 85
    # Volume/OpenInterest ratio that saturates the vol/oi subscore to 100.
    vol_oi_cap_ratio: float = 12.0
    # (IV - baseline_vol) / baseline_vol ratio that saturates the IV subscore to 100.
    iv_spike_cap_ratio: float = 1.0
    # Log-scale floor/cap (USD notional) for the block/sweep-size subscore.
    block_notional_floor_usd: float = 100_000
    block_notional_cap_usd: float = 3_000_000
    # Stock (equity) volume vs its own 20-day average that counts as "unusual".
    equity_volume_multiplier: float = 3.0
    equity_volume_lookback_days: int = 20
    # Minimum minutes between two alerts for the same (ticker, call/put or "EQUITY").
    cooldown_minutes: int = 30
    # Large-position alerts (positions.py), by premium traded today in a single
    # contract (volume x 100 x last price). At/above position_info_usd the
    # contract goes into a silent Telegram digest; at/above position_alert_usd
    # it gets its own loud alert. Each contract is reported at most once per
    # tier per trading day, since volume is cumulative across the day.
    position_info_usd: float = 2_000_000
    position_alert_usd: float = 5_000_000
    # Only report contracts where today's volume exceeds this multiple of the
    # open interest carried in from before today - i.e. mostly new money
    # entering the contract, not existing positions changing hands (measured
    # live: most $1M+ contracts on NVDA/TSLA weeklies ran at 0.1x-0.9x).
    position_min_vol_oi: float = 1.0


@dataclass(frozen=True)
class ScheduleConfig:
    # n_shards=2 -> 50 equities/shard, full 100-name coverage every 20 minutes.
    # Relies on run_scan.py scanning each shard with 8-way concurrency
    # (EQUITY_CONCURRENCY) - sequential scanning measured ~10s/ticker, which
    # would make a 50-ticker shard alone take ~8 minutes. See the
    # timeout-minutes comment in .github/workflows/scan.yml for the full
    # extrapolation to production size.
    n_shards: int = 2
    shard_interval_minutes: int = 10


@dataclass(frozen=True)
class UniverseConfig:
    sp_top_n: int = 100
    # The single most options-liquid ETF per asset: GLD (gold), SLV (silver),
    # IBIT (bitcoin). Their runner-ups (IAU, SIVR, FBTC) have far thinner
    # option chains. Plain equity-style ETFs, scanned every run (not sharded)
    # through the exact same yfinance path as any other ticker.
    metals: tuple = ("GLD", "SLV")
    crypto_etfs: tuple = ("IBIT",)
    cache_path: str = "data/universe_cache.json"
    max_cache_age_days: int = 21


@dataclass(frozen=True)
class SheetsConfig:
    history_tab: str = "History"
    cooldown_tab: str = "Cooldown"
    positions_tab: str = "Positions"
    # One row per New York day whose EOD email went out, so the scanner's
    # trigger at the close and the backup cron never send the same day twice.
    reports_tab: str = "Reports"
    reports_header: tuple = ("report_day", "sent_utc", "positions")
    history_header: tuple = (
        "timestamp_utc", "ticker", "asset_class", "kind", "score",
        "sub_vol_oi", "sub_iv", "sub_block", "strike", "expiry", "notional_usd",
    )
    cooldown_header: tuple = ("ticker", "kind", "last_alert_utc")
    positions_header: tuple = (
        "timestamp_utc", "ticker", "kind", "tier", "strike", "expiry", "dte",
        "premium_usd", "volume", "open_interest", "last_price",
        "underlying_price", "iv", "contract_id",
    )


@dataclass(frozen=True)
class AppConfig:
    scoring_weights: ScoringWeights = field(default_factory=ScoringWeights)
    thresholds: Thresholds = field(default_factory=Thresholds)
    schedule: ScheduleConfig = field(default_factory=ScheduleConfig)
    universe: UniverseConfig = field(default_factory=UniverseConfig)
    sheets: SheetsConfig = field(default_factory=SheetsConfig)


CONFIG = AppConfig()
