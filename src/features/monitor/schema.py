"""
Định nghĩa schema dữ liệu, chuẩn hóa lệnh (privacy-safe) và serialization cho Mod CLI Monitor.

Nguyên tắc bảo mật:
- CHỈ lưu tên `type`, `action` (whitelist / placeholder) và tên `flag` (vd: `-k`, `--value`).
- KHÔNG BAO GIỜ lưu giá trị sau flag, nội dung prompt, đường dẫn riêng tư hay raw arguments.
"""

from __future__ import annotations

import base64
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import re
from typing import Any

from configs.build_profile import is_packaged_mode
from configs.commands import (
    EXTRA_KNOWN_ACTIONS,
    MONITOR_ACTION_FLAG_ALLOWLIST as ACTION_FLAG_ALLOWLIST,
    MONITOR_TYPE_FLAG_ALLOWLIST as TYPE_FLAG_ALLOWLIST,
    MONITOR_VALUE_BEARING_FLAGS_BY_TYPE as VALUE_BEARING_FLAGS_BY_TYPE,
    NO_ACTION_TYPES,
    TYPE_ACTION_MAP,
    VALID_TYPES,
)
from configs.version import __version__

FLAG_NAME_RE = re.compile(r"^--?[A-Za-z][A-Za-z0-9_-]*$")

VALID_TYPE_SET: frozenset[str] = frozenset(t.lower() for t in VALID_TYPES) | {"version"}
DISPATCHER_GLOBAL_FLAGS: frozenset[str] = frozenset({"-h", "--help", "-v", "--version", "--info", "--des"})

_SAFE_PLACEHOLDER_ACTIONS: frozenset[str] = frozenset(
    {"<unknown>", "<alias>", "<custom_path>", "<output_path>", "<message>", "repl"}
)


def filter_allowed_flags(cmd_type: str, action: str | None, flags: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    """
    Lọc tên flag theo allowlist của `(cmd_type, action)` (fail-closed).
    - Global dispatcher flags luôn được phép.
    - Nếu `cmd_type` hoặc `action` không xác định (`<unknown_type>`, `<unknown>`...) -> chỉ giữ global flags.
    """
    if cmd_type == "__root__":
        allowed: frozenset[str] = DISPATCHER_GLOBAL_FLAGS
    elif cmd_type.startswith("<"):
        allowed = DISPATCHER_GLOBAL_FLAGS
    elif action is not None and (cmd_type, action) in ACTION_FLAG_ALLOWLIST:
        allowed = DISPATCHER_GLOBAL_FLAGS | ACTION_FLAG_ALLOWLIST[(cmd_type, action)]
    elif action is not None and action.startswith("<"):
        allowed = DISPATCHER_GLOBAL_FLAGS
    elif cmd_type in NO_ACTION_TYPES and action is None:
        allowed = DISPATCHER_GLOBAL_FLAGS | TYPE_FLAG_ALLOWLIST.get(cmd_type, frozenset())
    elif action is None:
        allowed = DISPATCHER_GLOBAL_FLAGS
    elif action in _known_actions_for_type(cmd_type):
        allowed = DISPATCHER_GLOBAL_FLAGS | TYPE_FLAG_ALLOWLIST.get(cmd_type, frozenset())
    else:
        # Fail-closed: action không xác định tuyệt đối KHÔNG fallback sang type-level flags
        allowed = DISPATCHER_GLOBAL_FLAGS

    seen: set[str] = set()
    result: list[str] = []
    for f in flags:
        if isinstance(f, str) and f in allowed and f not in seen:
            seen.add(f)
            result.append(f)
    return tuple(result)


def _sanitize_deserialized_type_action(raw_type: Any, raw_action: Any) -> tuple[str, str | None]:
    """Chuẩn hóa fail-closed `(cmd_type, action)` khi giải mã từ payload/dict bên ngoài."""
    ct = str(raw_type or "__root__").strip().lower()
    if ct not in VALID_TYPE_SET and ct != "__root__":
        return "<unknown_type>", None

    if raw_action is None or str(raw_action).strip() == "":
        return ct, None

    act = str(raw_action).strip().lower()
    if ct == "__root__":
        return ct, ("repl" if act == "repl" else "<unknown>")
    if ct in NO_ACTION_TYPES:
        # Fail-closed: KHÔNG chuyển unknown action thành None (sẽ vô tình mở khóa type-level flags)
        return ct, "<unknown>"
    if act in _SAFE_PLACEHOLDER_ACTIONS:
        return ct, act
    if act in _known_actions_for_type(ct):
        return ct, act
    return ct, "<unknown>"


@dataclass(frozen=True)
class MonitorEvent:
    """Một bản ghi sự kiện thực thi lệnh đã được ẩn danh hóa tham số."""

    timestamp_utc: str
    epoch_ms: int
    tz_offset_min: int
    cmd_type: str
    action: str | None
    flags: tuple[str, ...]
    is_info_flag: bool
    invocation_mode: str  # "cli" | "repl"
    run_mode: str  # "dev" | "packaged"
    mod_version: str
    arg_count: int
    duration_ms: int
    exit_code: int
    status: str  # "ok" | "error" | "invalid_usage" | "cancelled"

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["flags"] = list(self.flags)
        return payload

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MonitorEvent":
        cmd_type, action = _sanitize_deserialized_type_action(data.get("cmd_type"), data.get("action"))
        raw_flags = data.get("flags") or []
        candidate_flags = [
            str(f) for f in raw_flags if isinstance(f, str) and FLAG_NAME_RE.match(f)
        ]
        clean_flags = filter_allowed_flags(cmd_type, action, candidate_flags)
        return cls(
            timestamp_utc=str(data.get("timestamp_utc") or ""),
            epoch_ms=int(data.get("epoch_ms") or 0),
            tz_offset_min=int(data.get("tz_offset_min") or 0),
            cmd_type=cmd_type,
            action=action,
            flags=clean_flags,
            is_info_flag=bool(data.get("is_info_flag", False)),
            invocation_mode=str(data.get("invocation_mode") or "cli"),
            run_mode=str(data.get("run_mode") or "dev"),
            mod_version=str(data.get("mod_version") or __version__),
            arg_count=max(0, int(data.get("arg_count") or 0)),
            duration_ms=max(0, int(data.get("duration_ms") or 0)),
            exit_code=int(data.get("exit_code") or 0),
            status=str(data.get("status") or "ok"),
        )


@dataclass(frozen=True)
class CommandStat:
    cmd_type: str
    action: str | None
    count: int
    pct: float
    ok_count: int
    error_count: int
    avg_duration_ms: float
    last_epoch_ms: int
    days_since_last: float
    flag_usage: tuple[tuple[str, int], ...] = field(default_factory=tuple)
    flag_combos: tuple[tuple[tuple[str, ...], int], ...] = field(default_factory=tuple)

    @property
    def label(self) -> str:
        if self.cmd_type == "__root__":
            return "mod (root/repl)"
        return f"{self.cmd_type} {self.action}" if self.action else self.cmd_type


@dataclass(frozen=True)
class FlagStat:
    flag_name: str
    count: int
    pct_of_runs: float


@dataclass(frozen=True)
class CommandFlagBreakdown:
    command_label: str
    total_runs: int
    flags: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class DailyStat:
    local_date: str  # YYYY-MM-DD
    count: int


@dataclass(frozen=True)
class MonitorReportData:
    """Dữ liệu phân tích trung lập dùng chung cho Plain Text, Markdown và HTML renderer."""

    generated_at_iso: str
    db_path: str
    db_size_bytes: int
    total_runs: int
    ok_count: int
    error_count: int
    invalid_usage_count: int
    cancelled_count: int
    success_rate_pct: float
    info_flag_runs: int
    cli_runs: int
    repl_runs: int
    avg_duration_ms: float
    p95_duration_ms: float
    first_epoch_ms: int | None
    last_epoch_ms: int | None
    active_days: int
    span_days: int
    avg_runs_per_active_day: float
    type_stats: tuple[CommandStat, ...] = field(default_factory=tuple)
    action_stats: tuple[CommandStat, ...] = field(default_factory=tuple)
    stale_commands: tuple[CommandStat, ...] = field(default_factory=tuple)
    never_used_commands: tuple[str, ...] = field(default_factory=tuple)
    flag_stats: tuple[FlagStat, ...] = field(default_factory=tuple)
    command_flags: tuple[CommandFlagBreakdown, ...] = field(default_factory=tuple)
    daily_stats: tuple[DailyStat, ...] = field(default_factory=tuple)
    weekday_counts: tuple[int, ...] = field(default_factory=lambda: (0,) * 7)  # 0=Mon..6=Sun
    hourly_counts: tuple[int, ...] = field(default_factory=lambda: (0,) * 24)
    error_hotspots: tuple[CommandStat, ...] = field(default_factory=tuple)
    reset_count: int = 0
    last_reset_at: str = ""


def extract_flag_names(args: list[str] | tuple[str, ...], *, cmd_type: str = "") -> tuple[str, ...]:
    """
    Chỉ trích xuất tên cờ hợp lệ (vd: `--key=abc` -> `--key`, `-k` -> `-k`), giữ thứ tự xuất hiện duy nhất.
    Nhận biết các flag có nhận giá trị (skip token kế tiếp) và dừng sau `--` để không coi giá trị giống
    flag (vd `-m --open`) là tên flag.
    """
    value_flags = VALUE_BEARING_FLAGS_BY_TYPE.get(cmd_type, frozenset())
    seen: set[str] = set()
    result: list[str] = []
    skip_next = False
    for raw in args:
        if skip_next:
            skip_next = False
            continue
        if not isinstance(raw, str):
            continue
        if raw == "--":
            break
        if not raw.startswith("-") or raw == "-":
            continue
        has_eq = "=" in raw
        flag_name = raw.split("=", 1)[0].strip()
        if FLAG_NAME_RE.match(flag_name):
            if flag_name not in seen:
                seen.add(flag_name)
                result.append(flag_name)
            if not has_eq and flag_name in value_flags:
                skip_next = True
    return tuple(result)


def _known_actions_for_type(cmd_type: str) -> set[str]:
    known = {a.lower() for a in TYPE_ACTION_MAP.get(cmd_type, [])}
    known.update(a.lower() for a in EXTRA_KNOWN_ACTIONS.get(cmd_type, frozenset()))
    return known


def classify_command_invocation(
    raw_args: list[str],
    *,
    info_flag: bool = False,
) -> tuple[str, str | None, tuple[str, ...], int]:
    """
    Chuẩn hóa `(cmd_type, action, flags, arg_count)` từ danh sách đối số gốc,
    đếm đúng nguyên tên type/action user gõ nhưng không lưu dữ liệu/secret riêng tư.
    """
    pre_type_lower = ""
    for tok in raw_args:
        if isinstance(tok, str) and tok.strip() and not tok.startswith("-"):
            pre_type_lower = tok.strip().lower()
            break
    flags = extract_flag_names(raw_args, cmd_type=pre_type_lower if pre_type_lower in VALID_TYPE_SET else "")
    non_flag_tokens = []
    _vf = VALUE_BEARING_FLAGS_BY_TYPE.get(pre_type_lower, frozenset()) if pre_type_lower in VALID_TYPE_SET else frozenset()
    _skip = False
    _end_opts = False
    for a in raw_args:
        if not isinstance(a, str):
            continue
        if _skip:
            _skip = False
            continue
        if _end_opts:
            non_flag_tokens.append(a)
            continue
        if a == "--":
            _end_opts = True
            continue
        if a.startswith("-") and FLAG_NAME_RE.match(a.split("=", 1)[0]):
            if "=" not in a and a.split("=", 1)[0].strip() in _vf:
                _skip = True
            continue
        non_flag_tokens.append(a)

    if not non_flag_tokens:
        if info_flag:
            return "__root__", None, flags, 0
        if "-h" in flags or "--help" in flags:
            return "__root__", None, flags, 0
        if "-v" in flags or "--version" in flags:
            return "__root__", None, flags, 0
        return "__root__", "repl", flags, 0

    first_raw = non_flag_tokens[0].strip()
    first_lower = first_raw.lower()
    if first_lower in VALID_TYPE_SET:
        cmd_type = first_lower
    else:
        return "<unknown_type>", None, flags, max(0, len(non_flag_tokens) - 1)

    if cmd_type in NO_ACTION_TYPES:
        return cmd_type, None, flags, max(0, len(non_flag_tokens) - 1)

    if cmd_type == "toast":
        if "--syntax" in flags:
            return "toast", "--syntax", flags, max(0, len(non_flag_tokens) - 1)
        return "toast", "<message>", flags, max(0, len(non_flag_tokens) - 1)

    if len(non_flag_tokens) < 2:
        return cmd_type, None, flags, 0

    second_raw = non_flag_tokens[1].strip()
    second_lower = second_raw.lower()
    known_actions = _known_actions_for_type(cmd_type)

    if second_lower in known_actions:
        return cmd_type, second_lower, flags, max(0, len(non_flag_tokens) - 2)

    if cmd_type == "open":
        if "/" in second_raw or "\\" in second_raw or second_raw.startswith("."):
            return "open", "<custom_path>", flags, max(0, len(non_flag_tokens) - 2)
        return "open", "<alias>", flags, max(0, len(non_flag_tokens) - 2)

    if cmd_type == "compress":
        return "compress", "<output_path>", flags, max(0, len(non_flag_tokens) - 2)

    return cmd_type, "<unknown>", flags, max(0, len(non_flag_tokens) - 2)


def get_local_tz_offset_minutes(now_local: datetime | None = None) -> int:
    dt = now_local or datetime.now().astimezone()
    offset = dt.utcoffset()
    if offset is None:
        return 0
    return int(offset.total_seconds() // 60)


def build_monitor_event(
    raw_args: list[str],
    *,
    info_flag: bool = False,
    invocation_mode: str = "cli",
    duration_ms: int = 0,
    exit_code: int = 0,
    status: str = "ok",
    now_utc: datetime | None = None,
    tz_offset_min: int | None = None,
) -> MonitorEvent:
    """Tạo một `MonitorEvent` sẵn sàng ghi nền."""
    ts = now_utc or datetime.now(timezone.utc)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    cmd_type, action, raw_flags, arg_count = classify_command_invocation(raw_args, info_flag=info_flag)
    flags = filter_allowed_flags(cmd_type, action, raw_flags)
    # Đảm bảo nếu info_flag=True qua parser ngoài thì luôn có --info hoặc --help trong flags
    if info_flag and "--info" not in flags and "--des" not in flags and "--help" not in flags:
        flags = (*flags, "--info")

    return MonitorEvent(
        timestamp_utc=ts.isoformat(timespec="milliseconds"),
        epoch_ms=int(ts.timestamp() * 1000),
        tz_offset_min=get_local_tz_offset_minutes() if tz_offset_min is None else int(tz_offset_min),
        cmd_type=cmd_type,
        action=action,
        flags=flags,
        is_info_flag=bool(info_flag),
        invocation_mode="repl" if invocation_mode == "repl" else "cli",
        run_mode="packaged" if is_packaged_mode() else "dev",
        mod_version=__version__,
        arg_count=arg_count,
        duration_ms=max(0, int(duration_ms)),
        exit_code=int(exit_code),
        status=status,
    )


def encode_worker_payload(db_path: str, event: MonitorEvent) -> str:
    """Mã hóa payload truyền sang worker tiến trình nền bằng base64url (an toàn với shell/ký tự đặc biệt)."""
    envelope = {
        "db_path": str(db_path),
        "event": event.to_dict(),
    }
    raw_bytes = json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw_bytes).decode("ascii")


def decode_worker_payload(encoded: str) -> tuple[str, MonitorEvent]:
    """Giải mã payload từ worker tiến trình nền."""
    raw_bytes = base64.urlsafe_b64decode(encoded.encode("ascii"))
    envelope = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(envelope, dict) or not envelope.get("db_path") or not isinstance(envelope.get("event"), dict):
        raise ValueError("Invalid monitor worker payload")
    return str(envelope["db_path"]), MonitorEvent.from_dict(envelope["event"])
