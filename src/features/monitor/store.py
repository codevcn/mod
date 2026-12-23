"""
Lớp lưu trữ SQLite (`mod_monitor.db`) cho Mod CLI Monitor.
Sử dụng WAL mode + busy_timeout để an toàn khi nhiều terminal chạy song song.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import time
from typing import Any

from configs.version import __version__

DB_SCHEMA_VERSION = 1
REQUIRED_TABLES = ("meta", "command_events", "event_flags")

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS command_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp_utc TEXT NOT NULL,
    epoch_ms INTEGER NOT NULL,
    tz_offset_min INTEGER NOT NULL DEFAULT 0,
    cmd_type TEXT NOT NULL,
    action TEXT,
    is_info_flag INTEGER NOT NULL DEFAULT 0,
    invocation_mode TEXT NOT NULL DEFAULT 'cli',
    run_mode TEXT NOT NULL DEFAULT 'dev',
    mod_version TEXT NOT NULL,
    arg_count INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    exit_code INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ok'
);

CREATE TABLE IF NOT EXISTS event_flags (
    event_id INTEGER NOT NULL,
    flag_name TEXT NOT NULL,
    FOREIGN KEY (event_id) REFERENCES command_events(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_events_epoch_ms ON command_events(epoch_ms);
CREATE INDEX IF NOT EXISTS idx_events_type_action ON command_events(cmd_type, action);
CREATE INDEX IF NOT EXISTS idx_events_status ON command_events(status);
CREATE INDEX IF NOT EXISTS idx_flags_name ON event_flags(flag_name);
CREATE INDEX IF NOT EXISTS idx_flags_event_id ON event_flags(event_id);
"""


def _connect(db_path: Path, *, timeout_sec: float = 3.0) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=timeout_sec)
    conn.execute("PRAGMA busy_timeout = 3000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_monitor_db(db_path: Path | str) -> dict[str, Any]:
    """Khởi tạo file `mod_monitor.db` mới (hoặc đảm bảo schema hợp lệ nếu đã tồn tại) và self-test ghi/đọc."""
    target = Path(db_path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    conn = _connect(target)
    try:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.executescript(_SCHEMA_SQL)
        conn.execute(
            "INSERT OR IGNORE INTO meta (key, value) VALUES (?, ?)",
            ("schema_version", str(DB_SCHEMA_VERSION)),
        )
        conn.execute(
            "INSERT OR IGNORE INTO meta (key, value) VALUES (?, ?)",
            ("created_at", now_iso),
        )
        conn.execute(
            "INSERT OR IGNORE INTO meta (key, value) VALUES (?, ?)",
            ("reset_count", "0"),
        )
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            ("app_version", __version__),
        )
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            ("last_verified_at", now_iso),
        )
        conn.commit()
    finally:
        conn.close()

    return check_monitor_health(target, verify_write=True)


def check_monitor_health(db_path: Path | str, *, verify_write: bool = False) -> dict[str, Any]:
    """Kiểm tra toàn diện sự tồn tại, quyền đọc/ghi và tính toàn vẹn của `mod_monitor.db`."""
    target = Path(db_path)
    result: dict[str, Any] = {
        "ok": False,
        "db_path": str(target),
        "dir_exists": target.parent.is_dir(),
        "file_exists": target.is_file(),
        "file_size_bytes": 0,
        "schema_version": "",
        "event_count": 0,
        "flag_count": 0,
        "reset_count": 0,
        "last_reset_at": "",
        "first_epoch_ms": None,
        "last_epoch_ms": None,
        "integrity": "",
        "writable": False,
        "errors": [],
    }

    if not target.parent.is_dir():
        result["errors"].append(f"Thư mục chứa tệp monitor không tồn tại: {target.parent}")
        return result
    if not target.is_file():
        result["errors"].append(f"Không tìm thấy tệp cơ sở dữ liệu monitor: {target}")
        return result

    try:
        result["file_size_bytes"] = target.stat().st_size
    except OSError as exc:
        result["errors"].append(f"Không đọc được thông tin tệp: {exc}")
        return result

    conn: sqlite3.Connection | None = None
    try:
        conn = _connect(target, timeout_sec=3.0)
        integrity_row = conn.execute("PRAGMA quick_check;").fetchone()
        integrity_val = str(integrity_row[0]) if integrity_row else ""
        result["integrity"] = integrity_val
        if integrity_val.lower() != "ok":
            result["errors"].append(f"Kiểm tra toàn vẹn SQLite không đạt: {integrity_val}")
            return result

        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table';").fetchall()
        }
        missing_tables = [t for t in REQUIRED_TABLES if t not in tables]
        if missing_tables:
            result["errors"].append(f"Thiếu bảng dữ liệu bắt buộc: {', '.join(missing_tables)}")
            return result

        ver_row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version';").fetchone()
        result["schema_version"] = str(ver_row[0]) if ver_row else ""

        meta_rows = dict(conn.execute("SELECT key, value FROM meta;").fetchall())
        try:
            result["reset_count"] = max(0, int(meta_rows.get("reset_count", "0") or "0"))
        except ValueError:
            result["reset_count"] = 0
        result["last_reset_at"] = str(meta_rows.get("last_reset_at") or "")

        stats_row = conn.execute(
            "SELECT COUNT(*), MIN(epoch_ms), MAX(epoch_ms) FROM command_events;"
        ).fetchone()
        if stats_row:
            result["event_count"] = int(stats_row[0] or 0)
            result["first_epoch_ms"] = int(stats_row[1]) if stats_row[1] is not None else None
            result["last_epoch_ms"] = int(stats_row[2]) if stats_row[2] is not None else None

        flag_row = conn.execute("SELECT COUNT(*) FROM event_flags;").fetchone()
        result["flag_count"] = int(flag_row[0] or 0) if flag_row else 0

        if verify_write:
            now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
            conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                ("last_verified_at", now_iso),
            )
            conn.commit()
        result["writable"] = True
        result["ok"] = True
    except (sqlite3.Error, OSError) as exc:
        result["errors"].append(f"Lỗi truy cập SQLite: {exc}")
    finally:
        if conn is not None:
            conn.close()

    return result


def record_event_dict(db_path: Path | str, event_data: dict[str, Any], *, retries: int = 3) -> bool:
    """Ghi một dict sự kiện đã ẩn danh vào SQLite (không import `schema`/`utils` để worker cực nhẹ)."""
    target = Path(db_path)
    if not target.is_file() or not isinstance(event_data, dict):
        return False

    timestamp_utc = str(event_data.get("timestamp_utc") or "")
    epoch_ms = int(event_data.get("epoch_ms") or 0)
    tz_offset_min = int(event_data.get("tz_offset_min") or 0)
    cmd_type = str(event_data.get("cmd_type") or "__root__")
    raw_action = event_data.get("action")
    action = str(raw_action) if raw_action is not None and str(raw_action) != "" else None
    is_info_flag = 1 if bool(event_data.get("is_info_flag", False)) else 0
    invocation_mode = str(event_data.get("invocation_mode") or "cli")
    run_mode = str(event_data.get("run_mode") or "dev")
    mod_version = str(event_data.get("mod_version") or __version__)
    arg_count = max(0, int(event_data.get("arg_count") or 0))
    duration_ms = max(0, int(event_data.get("duration_ms") or 0))
    exit_code = int(event_data.get("exit_code") or 0)
    status = str(event_data.get("status") or "ok")
    raw_flags = event_data.get("flags") or []
    flags = [str(f) for f in raw_flags if isinstance(f, str) and f.startswith("-")]

    for attempt in range(max(1, retries)):
        conn: sqlite3.Connection | None = None
        try:
            conn = _connect(target, timeout_sec=3.0)
            cur = conn.execute(
                """
                INSERT INTO command_events (
                    timestamp_utc, epoch_ms, tz_offset_min, cmd_type, action,
                    is_info_flag, invocation_mode, run_mode, mod_version,
                    arg_count, duration_ms, exit_code, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    timestamp_utc,
                    epoch_ms,
                    tz_offset_min,
                    cmd_type,
                    action,
                    is_info_flag,
                    invocation_mode,
                    run_mode,
                    mod_version,
                    arg_count,
                    duration_ms,
                    exit_code,
                    status,
                ),
            )
            event_id = cur.lastrowid
            if event_id is not None and flags:
                conn.executemany(
                    "INSERT INTO event_flags (event_id, flag_name) VALUES (?, ?)",
                    [(int(event_id), fl) for fl in flags],
                )
            conn.commit()
            return True
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if ("locked" in msg or "busy" in msg) and attempt + 1 < retries:
                time.sleep(0.05 * (attempt + 1))
                continue
            return False
        except (sqlite3.Error, OSError):
            return False
        finally:
            if conn is not None:
                conn.close()
    return False


def record_event(db_path: Path | str, event: Any, *, retries: int = 3) -> bool:
    """Ghi một `MonitorEvent` (hoặc dict) vào SQLite một cách an toàn (fail-safe, hỗ trợ retry khi busy)."""
    payload = event.to_dict() if hasattr(event, "to_dict") else event
    return record_event_dict(db_path, payload, retries=retries)


def fetch_monitor_meta(db_path: Path | str) -> dict[str, str]:
    """Đọc toàn bộ bảng `meta` của tệp `mod_monitor.db`."""
    target = Path(db_path)
    if not target.is_file():
        return {}
    conn = _connect(target, timeout_sec=3.0)
    try:
        rows = conn.execute("SELECT key, value FROM meta;").fetchall()
        return {str(k): str(v) for k, v in rows}
    except sqlite3.Error:
        return {}
    finally:
        conn.close()


def reset_monitor_data(db_path: Path | str) -> dict[str, Any]:
    """
    Xóa toàn bộ dữ liệu trong `command_events` & `event_flags` trong 1 transaction nguyên tử,
    đặt lại `sqlite_sequence`, và tăng `meta.reset_count` (+1) kèm `meta.last_reset_at`.
    Nếu DB đang có 0 bản ghi, KHÔNG xóa và KHÔNG tăng `reset_count`.
    """
    target = Path(db_path).resolve()
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    conn = _connect(target, timeout_sec=5.0)
    try:
        conn.execute("BEGIN IMMEDIATE;")
        ev_cnt_row = conn.execute("SELECT COUNT(*) FROM command_events;").fetchone()
        fl_cnt_row = conn.execute("SELECT COUNT(*) FROM event_flags;").fetchone()
        deleted_events = int(ev_cnt_row[0] or 0) if ev_cnt_row else 0
        deleted_flags = int(fl_cnt_row[0] or 0) if fl_cnt_row else 0

        meta_rows = dict(conn.execute("SELECT key, value FROM meta;").fetchall())
        try:
            current_resets = max(0, int(meta_rows.get("reset_count", "0") or "0"))
        except ValueError:
            current_resets = 0
        last_reset_at = str(meta_rows.get("last_reset_at") or "")

        if deleted_events == 0 and deleted_flags == 0:
            conn.rollback()
            return {
                "reset": False,
                "deleted_events": 0,
                "deleted_flags": 0,
                "reset_count": current_resets,
                "last_reset_at": last_reset_at,
                "file_size_bytes": target.stat().st_size if target.is_file() else 0,
            }

        conn.execute("DELETE FROM event_flags;")
        conn.execute("DELETE FROM command_events;")

        has_seq = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sqlite_sequence';"
        ).fetchone()
        if has_seq:
            conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('command_events', 'event_flags');")

        new_resets = current_resets + 1
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            ("reset_count", str(new_resets)),
        )
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            ("last_reset_at", now_iso),
        )
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()

    # Thu gọn tệp DB & WAL ngoài transaction (lỗi khóa tạm thời không làm fail kết quả reset đã commit)
    try:
        vac_conn = _connect(target, timeout_sec=5.0)
        try:
            vac_conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            vac_conn.execute("VACUUM;")
        finally:
            vac_conn.close()
    except sqlite3.Error:
        pass

    return {
        "reset": True,
        "deleted_events": deleted_events,
        "deleted_flags": deleted_flags,
        "reset_count": new_resets,
        "last_reset_at": now_iso,
        "file_size_bytes": target.stat().st_size if target.is_file() else 0,
    }


def fetch_all_events_for_analytics(db_path: Path | str) -> list[dict[str, Any]]:
    """Đọc toàn bộ sự kiện và cờ đi kèm bằng query tối ưu phục vụ lớp `analytics.py`."""
    target = Path(db_path)
    conn = _connect(target, timeout_sec=5.0)
    conn.row_factory = sqlite3.Row
    try:
        events_rows = conn.execute(
            """
            SELECT id, epoch_ms, tz_offset_min, cmd_type, action, is_info_flag,
                   invocation_mode, duration_ms, exit_code, status
            FROM command_events
            ORDER BY epoch_ms ASC, id ASC
            """
        ).fetchall()

        flags_by_event: dict[int, list[str]] = {}
        for row in conn.execute("SELECT event_id, flag_name FROM event_flags;").fetchall():
            flags_by_event.setdefault(int(row["event_id"]), []).append(str(row["flag_name"]))

        result: list[dict[str, Any]] = []
        for row in events_rows:
            ev_id = int(row["id"])
            result.append(
                {
                    "id": ev_id,
                    "epoch_ms": int(row["epoch_ms"]),
                    "tz_offset_min": int(row["tz_offset_min"]),
                    "cmd_type": str(row["cmd_type"]),
                    "action": row["action"],
                    "is_info_flag": bool(row["is_info_flag"]),
                    "invocation_mode": str(row["invocation_mode"]),
                    "duration_ms": int(row["duration_ms"]),
                    "exit_code": int(row["exit_code"]),
                    "status": str(row["status"]),
                    "flags": flags_by_event.get(ev_id, []),
                }
            )
        return result
    finally:
        conn.close()
