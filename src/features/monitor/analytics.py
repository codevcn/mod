"""
Lớp phân tích dữ liệu lịch sử sử dụng Mod CLI (`MonitorReportData` trung lập, không gắn format).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import math
from pathlib import Path
from typing import Any

from configs.build_profile import filter_actions_for_profile, is_type_allowed_in_profile
from features.monitor.schema import (
    CommandFlagBreakdown,
    CommandStat,
    DailyStat,
    FlagStat,
    MonitorReportData,
)
from features.monitor.store import fetch_all_events_for_analytics, fetch_monitor_meta
from utils.interactive_cli import TYPE_ACTION_MAP

# Các type/action alias luôn giữ nguyên tên user đã gõ; coverage kiểm tra theo TYPE_ACTION_MAP
EXCLUDED_COVERAGE_TYPES: frozenset[str] = frozenset()


def _percentile(values: list[int], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return float(ordered[idx])


def _local_datetime_from_epoch(epoch_ms: int, tz_offset_min: int) -> datetime:
    tz = timezone(timedelta(minutes=tz_offset_min))
    return datetime.fromtimestamp(epoch_ms / 1000.0, tz=timezone.utc).astimezone(tz)


def _format_utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _build_never_used_commands(observed_pairs: set[tuple[str, str | None]], observed_types: set[str]) -> tuple[str, ...]:
    """Đối chiếu với `TYPE_ACTION_MAP` để liệt kê mọi `type`/`action` chưa từng được gọi."""
    unused: list[str] = []
    for cmd_type in sorted(TYPE_ACTION_MAP.keys()):
        if cmd_type in EXCLUDED_COVERAGE_TYPES or not is_type_allowed_in_profile(cmd_type):
            continue
        actions = sorted(filter_actions_for_profile(cmd_type, TYPE_ACTION_MAP.get(cmd_type, [])))
        if not actions:
            if cmd_type not in observed_types:
                unused.append(cmd_type)
            continue
        for act in actions:
            if (cmd_type, act.lower()) not in observed_pairs:
                unused.append(f"{cmd_type} {act}")
    return tuple(unused)


def build_report_data(
    db_path: Path | str,
    *,
    now_utc: datetime | None = None,
) -> MonitorReportData:
    """Tổng hợp báo cáo toàn diện từ `mod_monitor.db`."""
    target = Path(db_path)
    db_size = target.stat().st_size if target.is_file() else 0
    now_dt = now_utc or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    now_ms = int(now_dt.timestamp() * 1000)

    events = fetch_all_events_for_analytics(target)
    meta = fetch_monitor_meta(target)
    try:
        reset_count = max(0, int(meta.get("reset_count", "0") or "0"))
    except ValueError:
        reset_count = 0
    last_reset_at = str(meta.get("last_reset_at") or "")
    total = len(events)

    if total == 0:
        return MonitorReportData(
            generated_at_iso=_format_utc_iso(now_dt),
            db_path=str(target),
            db_size_bytes=db_size,
            total_runs=0,
            ok_count=0,
            error_count=0,
            invalid_usage_count=0,
            cancelled_count=0,
            success_rate_pct=0.0,
            info_flag_runs=0,
            cli_runs=0,
            repl_runs=0,
            avg_duration_ms=0.0,
            p95_duration_ms=0.0,
            first_epoch_ms=None,
            last_epoch_ms=None,
            active_days=0,
            span_days=0,
            avg_runs_per_active_day=0.0,
            never_used_commands=_build_never_used_commands(set(), set()),
            reset_count=reset_count,
            last_reset_at=last_reset_at,
        )

    ok_count = 0
    error_count = 0
    invalid_usage_count = 0
    cancelled_count = 0
    info_flag_runs = 0
    cli_runs = 0
    repl_runs = 0
    durations: list[int] = []

    type_agg: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"count": 0, "ok": 0, "err": 0, "dur_sum": 0, "last_ms": 0, "flags": Counter(), "combos": Counter()}
    )
    pair_agg: dict[tuple[str, str | None], dict[str, Any]] = defaultdict(
        lambda: {"count": 0, "ok": 0, "err": 0, "dur_sum": 0, "last_ms": 0, "flags": Counter(), "combos": Counter()}
    )
    flag_counter: Counter[str] = Counter()
    cmd_flag_counters: dict[str, Counter[str]] = defaultdict(Counter)
    cmd_totals_for_flags: Counter[str] = Counter()

    daily_counter: Counter[str] = Counter()
    weekday_counts = [0] * 7
    hourly_counts = [0] * 24

    first_ms = int(events[0]["epoch_ms"])
    last_ms = int(events[-1]["epoch_ms"])

    for ev in events:
        status = ev["status"]
        if status == "ok":
            ok_count += 1
        elif status == "invalid_usage":
            invalid_usage_count += 1
        elif status == "cancelled":
            cancelled_count += 1
        else:
            error_count += 1

        if ev["is_info_flag"]:
            info_flag_runs += 1
        if ev["invocation_mode"] == "repl":
            repl_runs += 1
        else:
            cli_runs += 1

        dur = int(ev["duration_ms"])
        durations.append(dur)

        cmd_type = str(ev["cmd_type"])
        action = ev["action"]
        ep = int(ev["epoch_ms"])
        is_err = status in ("error", "invalid_usage")

        t_rec = type_agg[cmd_type]
        t_rec["count"] += 1
        t_rec["ok"] += 1 if status == "ok" else 0
        t_rec["err"] += 1 if is_err else 0
        t_rec["dur_sum"] += dur
        if ep > t_rec["last_ms"]:
            t_rec["last_ms"] = ep

        pair_key = (cmd_type, action)
        p_rec = pair_agg[pair_key]
        p_rec["count"] += 1
        p_rec["ok"] += 1 if status == "ok" else 0
        p_rec["err"] += 1 if is_err else 0
        p_rec["dur_sum"] += dur
        if ep > p_rec["last_ms"]:
            p_rec["last_ms"] = ep

        cmd_label = "mod (root/repl)" if cmd_type == "__root__" else (f"{cmd_type} {action}" if action else cmd_type)
        ev_flags: list[str] = ev.get("flags") or []
        combo_key = tuple(sorted(set(ev_flags)))
        t_rec["combos"][combo_key] += 1
        p_rec["combos"][combo_key] += 1
        if ev_flags:
            cmd_totals_for_flags[cmd_label] += 1
            for fl in ev_flags:
                flag_counter[fl] += 1
                cmd_flag_counters[cmd_label][fl] += 1
                t_rec["flags"][fl] += 1
                p_rec["flags"][fl] += 1

        local_dt = _local_datetime_from_epoch(ep, int(ev["tz_offset_min"]))
        daily_counter[local_dt.strftime("%Y-%m-%d")] += 1
        weekday_counts[local_dt.weekday()] += 1
        hourly_counts[local_dt.hour] += 1

    def _to_stat(cmd_type: str, action: str | None, rec: dict[str, Any]) -> CommandStat:
        cnt = int(rec["count"])
        last_ep = int(rec["last_ms"])
        days_ago = max(0.0, (now_ms - last_ep) / 86_400_000.0)
        return CommandStat(
            cmd_type=cmd_type,
            action=action,
            count=cnt,
            pct=(cnt / total) * 100.0,
            ok_count=int(rec["ok"]),
            error_count=int(rec["err"]),
            avg_duration_ms=(rec["dur_sum"] / cnt) if cnt else 0.0,
            last_epoch_ms=last_ep,
            days_since_last=days_ago,
            flag_usage=tuple(rec["flags"].most_common()),
            flag_combos=tuple(
                sorted(rec["combos"].items(), key=lambda kv: (-kv[1], kv[0]))
            ),
        )

    type_stats = tuple(
        sorted(
            (_to_stat(t, None, rec) for t, rec in type_agg.items()),
            key=lambda s: (-s.count, s.cmd_type),
        )
    )
    action_stats = tuple(
        sorted(
            (_to_stat(t, a, rec) for (t, a), rec in pair_agg.items()),
            key=lambda s: (-s.count, s.cmd_type, s.action or ""),
        )
    )

    # Lệnh đã từng dùng nhưng lâu nhất chưa đụng đến (giảm dần theo days_since_last)
    stale_commands = tuple(
        sorted(action_stats, key=lambda s: (s.last_epoch_ms, s.count, s.label))
    )

    error_hotspots = tuple(
        sorted(
            (s for s in action_stats if s.error_count > 0),
            key=lambda s: (-s.error_count, -s.count, s.label),
        )
    )

    observed_types = {s.cmd_type for s in type_stats if not s.cmd_type.startswith("<")}
    observed_pairs = {
        (s.cmd_type, s.action.lower() if s.action else None)
        for s in action_stats
        if not s.cmd_type.startswith("<") and (s.action is None or not s.action.startswith("<"))
    }
    never_used = _build_never_used_commands(observed_pairs, observed_types)

    flag_stats = tuple(
        FlagStat(
            flag_name=fl,
            count=cnt,
            pct_of_runs=(cnt / total) * 100.0,
        )
        for fl, cnt in flag_counter.most_common()
    )

    command_flags = tuple(
        CommandFlagBreakdown(
            command_label=label,
            total_runs=pair_total,
            flags=tuple(cmd_flag_counters[label].most_common(8)),
        )
        for label, pair_total in cmd_totals_for_flags.most_common(15)
    )

    # Chuỗi ngày liên tục tối đa 14 ngày gần nhất có dữ liệu
    sorted_dates = sorted(daily_counter.keys())
    daily_stats = tuple(
        DailyStat(local_date=d, count=daily_counter[d])
        for d in sorted_dates[-14:]
    )

    active_days = len(daily_counter)
    span_days = max(1, int(math.floor((last_ms - first_ms) / 86_400_000.0)) + 1)
    success_rate = (ok_count / total) * 100.0

    return MonitorReportData(
        generated_at_iso=_format_utc_iso(now_dt),
        db_path=str(target),
        db_size_bytes=db_size,
        total_runs=total,
        ok_count=ok_count,
        error_count=error_count,
        invalid_usage_count=invalid_usage_count,
        cancelled_count=cancelled_count,
        success_rate_pct=success_rate,
        info_flag_runs=info_flag_runs,
        cli_runs=cli_runs,
        repl_runs=repl_runs,
        avg_duration_ms=sum(durations) / total,
        p95_duration_ms=_percentile(durations, 95.0),
        first_epoch_ms=first_ms,
        last_epoch_ms=last_ms,
        active_days=active_days,
        span_days=span_days,
        avg_runs_per_active_day=total / active_days if active_days else 0.0,
        type_stats=type_stats,
        action_stats=action_stats,
        stale_commands=stale_commands,
        never_used_commands=never_used,
        flag_stats=flag_stats,
        command_flags=command_flags,
        daily_stats=daily_stats,
        weekday_counts=tuple(weekday_counts),
        hourly_counts=tuple(hourly_counts),
        error_hotspots=error_hotspots,
        reset_count=reset_count,
        last_reset_at=last_reset_at,
    )
