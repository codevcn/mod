"""
Strategy Renderers cho báo cáo `mod monitor report`:
- `txt`: Plain text thuần túy (không mã ANSI) dễ đọc trong terminal, Notepad hoặc pipe ra file.
- `md` (`markdown`): GitHub-Flavored Markdown.
- `html`: Báo cáo HTML5 tự chứa (inline CSS + thanh biểu đồ SVG/CSS thuần, offline 100%).
"""

from __future__ import annotations

from datetime import datetime
import html
from typing import Callable

from features.monitor.schema import MonitorReportData

WEEKDAY_LABELS = ("T2", "T3", "T4", "T5", "T6", "T7", "CN")


def normalize_report_format(raw_fmt: str) -> str:
    cleaned = raw_fmt.strip().lower()
    if cleaned == "markdown":
        return "md"
    if cleaned in ("txt", "text"):
        return "txt"
    if cleaned in ("md", "html"):
        return cleaned
    raise ValueError(f"Định dạng báo cáo không hỗ trợ: '{raw_fmt}'. Chỉ hỗ trợ: txt, md, markdown, html.")


def _fmt_epoch_local(epoch_ms: int | None) -> str:
    if epoch_ms is None:
        return "—"
    return datetime.fromtimestamp(epoch_ms / 1000.0).astimezone().strftime("%Y-%m-%d %H:%M")


def _fmt_days_ago(days: float) -> str:
    if days < 1.0:
        hours = days * 24.0
        if hours < 1.0:
            return f"{max(1, int(round(hours * 60)))} phút trước"
        return f"{hours:.1f} giờ trước"
    if days < 30.0:
        return f"{days:.1f} ngày trước"
    return f"{int(round(days))} ngày trước"


def _fmt_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def _ascii_bar(value: int | float, max_value: int | float, width: int = 18) -> str:
    if max_value <= 0 or value <= 0:
        return "░" * width
    filled = max(1, min(width, int(round((value / max_value) * width))))
    return ("█" * filled) + ("░" * (width - filled))


def render_txt(data: MonitorReportData) -> str:
    """Xuất báo cáo dạng Plain Text sạch (không chứa ANSI escape codes)."""
    sep = "=" * 78
    sub = "-" * 78
    lines: list[str] = [
        sep,
        "MOD CLI MONITOR REPORT (PLAIN TEXT)",
        f"Thời điểm tạo : {data.generated_at_iso}",
        f"Tệp dữ liệu   : {data.db_path} ({_fmt_size(data.db_size_bytes)})",
        sep,
        "",
        "1. TỔNG QUAN SỬ DỤNG",
        sub,
        f"  Tổng lượt chạy       : {data.total_runs}",
        f"  Số lần reset monitor : {data.reset_count}" + (f" (gần nhất: {data.last_reset_at})" if data.last_reset_at else ""),
    ]

    if data.total_runs == 0:
        lines.extend(
            [
                "  Trạng thái           : Chưa có dữ liệu lịch sử lệnh nào được ghi nhận.",
                "",
                f"  Số lệnh chưa từng dùng (theo TYPE_ACTION_MAP): {len(data.never_used_commands)}",
                "  Gợi ý: Hãy sử dụng các lệnh `mod ...` như bình thường rồi chạy lại `mod monitor report`.",
                sep,
            ]
        )
        return "\n".join(lines) + "\n"

    lines.extend(
        [
            f"  Khoảng thời gian     : {_fmt_epoch_local(data.first_epoch_ms)} -> {_fmt_epoch_local(data.last_epoch_ms)}",
            f"  Số ngày có hoạt động : {data.active_days}/{data.span_days} ngày (TB {data.avg_runs_per_active_day:.1f} lệnh/ngày hoạt động)",
            f"  Kết quả thực thi     : OK={data.ok_count} ({data.success_rate_pct:.1f}%) | Error={data.error_count} | Invalid={data.invalid_usage_count} | Cancelled={data.cancelled_count}",
            f"  Chế độ gọi           : CLI={data.cli_runs} | REPL={data.repl_runs} | Tra cứu --info/--help={data.info_flag_runs}",
            f"  Thời gian xử lý      : TB {data.avg_duration_ms:.0f} ms | P95 {data.p95_duration_ms:.0f} ms",
            "",
            "2. TẦN SUẤT THEO NHÓM LỆNH (TYPE)",
            sub,
            f"  {'Type':<18} {'Lượt':>6} {'Tỉ lệ':>7} {'OK/Err':>9} {'TB(ms)':>8}  {'Biểu đồ':<16} {'Lần cuối'}",
        ]
    )

    max_type = max((s.count for s in data.type_stats), default=0)
    for st in data.type_stats:
        lines.append(
            f"  {st.cmd_type:<18} {st.count:>6} {st.pct:>6.1f}% "
            f"{f'{st.ok_count}/{st.error_count}':>9} {st.avg_duration_ms:>8.0f}  "
            f"{_ascii_bar(st.count, max_type, 16)} {_fmt_days_ago(st.days_since_last)}"
        )

    lines.extend(
        [
            "",
            "3. TOP LỆNH (TYPE + ACTION) DÙNG NHIỀU NHẤT",
            sub,
            f"  {'Lệnh':<30} {'Lượt':>6} {'Tỉ lệ':>7} {'TB(ms)':>8}  {'Lần dùng cuối'}",
        ]
    )
    for st in data.action_stats[:20]:
        lines.append(
            f"  {st.label:<30} {st.count:>6} {st.pct:>6.1f}% {st.avg_duration_ms:>8.0f}  "
            f"{_fmt_epoch_local(st.last_epoch_ms)} ({_fmt_days_ago(st.days_since_last)})"
        )

    lines.extend(
        [
            "",
            "4. LỆNH DÙNG ÍT NHẤT & LÂU NHẤT CHƯA ĐỤNG ĐẾN",
            sub,
        ]
    )
    for st in data.stale_commands[:15]:
        lines.append(
            f"  {st.label:<30} {st.count:>4} lượt | lần cuối: {_fmt_epoch_local(st.last_epoch_ms)} ({_fmt_days_ago(st.days_since_last)})"
        )

    lines.extend(
        [
            "",
            f"5. CÁC LỆNH CHƯA TỪNG SỬ DỤNG ({len(data.never_used_commands)} mục)",
            sub,
        ]
    )
    if data.never_used_commands:
        preview = list(data.never_used_commands[:60])
        for i in range(0, len(preview), 3):
            chunk = preview[i : i + 3]
            lines.append("  " + " | ".join(f"{item:<24}" for item in chunk))
        if len(data.never_used_commands) > 60:
            lines.append(f"  ... và {len(data.never_used_commands) - 60} lệnh khác.")
    else:
        lines.append("  Tất cả lệnh hiện có đều đã từng được sử dụng!")

    lines.extend(
        [
            "",
            "6. TẦN SUẤT SỬ DỤNG CỜ (FLAGS)",
            sub,
        ]
    )
    if data.flag_stats:
        max_fl = data.flag_stats[0].count
        for fl in data.flag_stats[:20]:
            lines.append(
                f"  {fl.flag_name:<20} {fl.count:>6} ({fl.pct_of_runs:>5.1f}%)  {_ascii_bar(fl.count, max_fl, 18)}"
            )
    else:
        lines.append("  Chưa ghi nhận cờ (flag) nào.")

    if data.command_flags:
        lines.extend(["", "  Chi tiết cờ theo lệnh (Top 10):"])
        for cf in data.command_flags[:10]:
            flags_str = ", ".join(f"{k}({v})" for k, v in cf.flags)
            lines.append(f"    - {cf.command_label:<26}: {flags_str}")

    lines.extend(["", "7. XU HƯỚNG TẦN SUẤT SỬ DỤNG MOD CLI", sub])
    if data.daily_stats:
        max_d = max(d.count for d in data.daily_stats)
        lines.append("  Theo ngày (tối đa 14 ngày có hoạt động gần nhất):")
        for d in data.daily_stats:
            lines.append(f"    {d.local_date}  {d.count:>5}  {_ascii_bar(d.count, max_d, 22)}")

    max_wd = max(data.weekday_counts) if data.weekday_counts else 0
    lines.append("")
    lines.append("  Theo thứ trong tuần:")
    for idx, label in enumerate(WEEKDAY_LABELS):
        cnt = data.weekday_counts[idx]
        lines.append(f"    {label}  {cnt:>5}  {_ascii_bar(cnt, max_wd, 20)}")

    peak_hours = sorted(
        [(h, c) for h, c in enumerate(data.hourly_counts) if c > 0],
        key=lambda x: (-x[1], x[0]),
    )[:6]
    if peak_hours:
        lines.append("")
        lines.append("  Khung giờ dùng nhiều nhất: " + ", ".join(f"{h:02d}h ({c})" for h, c in peak_hours))

    if data.error_hotspots:
        lines.extend(["", "8. LỆNH HAY PHÁT SINH LỖI / SAI CÚ PHÁP", sub])
        for st in data.error_hotspots[:10]:
            err_pct = (st.error_count / st.count * 100.0) if st.count else 0.0
            lines.append(
                f"  {st.label:<30} lỗi={st.error_count}/{st.count} ({err_pct:.1f}%) | lần cuối: {_fmt_days_ago(st.days_since_last)}"
            )

    lines.append("")
    lines.append(sep)
    return "\n".join(lines) + "\n"


def render_md(data: MonitorReportData) -> str:
    """Xuất báo cáo dạng GitHub-Flavored Markdown."""
    lines: list[str] = [
        "# Mod CLI Monitor Report",
        "",
        f"- **Thời điểm tạo:** `{data.generated_at_iso}`",
        f"- **Tệp dữ liệu:** `{data.db_path}` ({_fmt_size(data.db_size_bytes)})",
        f"- **Tổng lượt chạy:** **{data.total_runs}**",
        f"- **Số lần reset monitor:** **{data.reset_count}**" + (f" (gần nhất: `{data.last_reset_at}`)" if data.last_reset_at else ""),
        "",
    ]

    if data.total_runs == 0:
        lines.extend(
            [
                "> Chưa có dữ liệu lịch sử lệnh nào được ghi nhận.",
                "",
                f"Số lệnh chưa từng dùng (theo `TYPE_ACTION_MAP`): **{len(data.never_used_commands)}**.",
                "",
            ]
        )
        return "\n".join(lines)

    lines.extend(
        [
            "## 1. Tổng quan",
            "",
            "| Chỉ số | Giá trị |",
            "| :--- | :--- |",
            f"| Khoảng thời gian | {_fmt_epoch_local(data.first_epoch_ms)} → {_fmt_epoch_local(data.last_epoch_ms)} |",
            f"| Ngày có hoạt động | **{data.active_days}/{data.span_days}** ngày (TB **{data.avg_runs_per_active_day:.1f}** lệnh/ngày) |",
            f"| Kết quả thực thi | OK: **{data.ok_count}** ({data.success_rate_pct:.1f}%) · Error: **{data.error_count}** · Invalid: **{data.invalid_usage_count}** · Cancelled: **{data.cancelled_count}** |",
            f"| Chế độ gọi | CLI: **{data.cli_runs}** · REPL: **{data.repl_runs}** · `--info`/`--help`: **{data.info_flag_runs}** |",
            f"| Độ trễ | TB: **{data.avg_duration_ms:.0f} ms** · P95: **{data.p95_duration_ms:.0f} ms** |",
            "",
            "## 2. Tần suất theo `type`",
            "",
            "| Type | Lượt | Tỉ lệ | OK / Lỗi | TB (ms) | Lần cuối |",
            "| :--- | ---: | ---: | :---: | ---: | :--- |",
        ]
    )
    for st in data.type_stats:
        lines.append(
            f"| `{st.cmd_type}` | {st.count} | {st.pct:.1f}% | {st.ok_count}/{st.error_count} | {st.avg_duration_ms:.0f} | {_fmt_days_ago(st.days_since_last)} |"
        )

    lines.extend(
        [
            "",
            "## 3. Top lệnh dùng nhiều nhất (type · action · flag)",
            "",
        ]
    )
    for st in data.action_stats[:25]:
        action_text = f"`{st.action}`" if st.action else "_(không có)_"
        lines.append(
            f"- **`{st.label}`** — **{st.count} lượt** ({st.pct:.1f}%) · "
            f"OK/Lỗi: `{st.ok_count}/{st.error_count}` · TB: `{st.avg_duration_ms:.0f} ms` · "
            f"Cuối: `{_fmt_epoch_local(st.last_epoch_ms)}` ({_fmt_days_ago(st.days_since_last)})"
        )
        lines.append(f"  - *(type: `{st.cmd_type}` · action: {action_text})*")
        if st.flag_usage:
            fl_summary = ", ".join(f"`{fl}` (`{cnt}`)" for fl, cnt in st.flag_usage)
            lines.append(f"  - Cờ đơn đã dùng: {fl_summary}")
        if st.flag_combos:
            lines.append("  - Biến thể gọi:")
            for combo, c_cnt in st.flag_combos:
                c_pct = (c_cnt / st.count * 100.0) if st.count else 0.0
                if combo:
                    combo_cmd = f"`{st.label} {' '.join(combo)}`"
                    lines.append(f"    - {combo_cmd} — `{c_cnt}` lượt ({c_pct:.1f}%)")
                else:
                    lines.append(f"    - `{st.label}` *(không cờ)* — `{c_cnt}` lượt ({c_pct:.1f}%)")

    lines.extend(
        [
            "",
            "## 4. Lệnh lâu nhất chưa đụng đến",
            "",
            "| Lệnh | Tổng lượt | Lần dùng cuối | Khoảng nghỉ |",
            "| :--- | ---: | :--- | :--- |",
        ]
    )
    for st in data.stale_commands[:20]:
        lines.append(
            f"| `{st.label}` | {st.count} | {_fmt_epoch_local(st.last_epoch_ms)} | {_fmt_days_ago(st.days_since_last)} |"
        )

    lines.extend(["", f"## 5. Lệnh chưa từng sử dụng ({len(data.never_used_commands)} mục)", ""])
    if data.never_used_commands:
        lines.append(", ".join(f"`{item}`" for item in data.never_used_commands))
    else:
        lines.append("Tất cả lệnh hiện có đều đã từng được sử dụng!")

    lines.extend(["", "## 6. Tần suất sử dụng cờ (`flag`)", ""])
    if data.flag_stats:
        lines.extend(["| Flag | Lượt | Tỉ lệ / tổng lượt |", "| :--- | ---: | ---: |"])
        for fl in data.flag_stats[:25]:
            lines.append(f"| `{fl.flag_name}` | {fl.count} | {fl.pct_of_runs:.1f}% |")
    else:
        lines.append("_Chưa ghi nhận cờ nào._")

    if data.command_flags:
        lines.extend(["", "### Cờ thường dùng theo lệnh", ""])
        for cf in data.command_flags[:12]:
            f_str = ", ".join(f"`{k}` ({v})" for k, v in cf.flags)
            lines.append(f"- **`{cf.command_label}`**: {f_str}")

    lines.extend(["", "## 7. Xu hướng tần suất sử dụng", ""])
    if data.daily_stats:
        lines.extend(["| Ngày | Số lệnh |", "| :--- | ---: |"])
        for d in data.daily_stats:
            lines.append(f"| {d.local_date} | {d.count} |")

    lines.extend(["", "| Thứ | Số lệnh |", "| :--- | ---: |"])
    for idx, label in enumerate(WEEKDAY_LABELS):
        lines.append(f"| {label} | {data.weekday_counts[idx]} |")

    if data.error_hotspots:
        lines.extend(
            [
                "",
                "## 8. Lệnh hay phát sinh lỗi",
                "",
                "| Lệnh | Lỗi / Tổng | Lần cuối |",
                "| :--- | :---: | :--- |",
            ]
        )
        for st in data.error_hotspots[:12]:
            lines.append(f"| `{st.label}` | {st.error_count}/{st.count} | {_fmt_days_ago(st.days_since_last)} |")

    return "\n".join(lines) + "\n"


def _html_bar_rows(items: list[tuple[str, int, str]], max_val: int, *, bar_class: str = "bar-fill") -> str:
    if not items:
        return '<p class="muted">Chưa có dữ liệu.</p>'
    parts: list[str] = []
    for label, count, extra in items:
        pct = (count / max_val * 100.0) if max_val > 0 else 0.0
        parts.append(
            f'<div class="bar-row">'
            f'<span class="bar-label">{html.escape(label)}</span>'
            f'<div class="bar-track"><div class="{bar_class}" style="width:{pct:.1f}%"></div></div>'
            f'<span class="bar-value">{count}{(" · " + html.escape(extra)) if extra else ""}</span>'
            f"</div>"
        )
    return "\n".join(parts)


def render_html(data: MonitorReportData) -> str:
    """Xuất báo cáo HTML5 tự chứa (offline, zero CDN, escape XSS đầy đủ)."""
    esc = html.escape
    max_type = max((s.count for s in data.type_stats), default=0)
    max_flag = max((f.count for f in data.flag_stats), default=0)
    max_day = max((d.count for d in data.daily_stats), default=0)
    max_hour = max(data.hourly_counts) if data.hourly_counts else 0

    type_bars = _html_bar_rows(
        [(s.cmd_type, s.count, f"{s.pct:.1f}%") for s in data.type_stats[:15]],
        max_type,
    )
    flag_bars = _html_bar_rows(
        [(f.flag_name, f.count, f"{f.pct_of_runs:.1f}%") for f in data.flag_stats[:15]],
        max_flag,
        bar_class="bar-fill bar-cyan",
    )
    daily_bars = _html_bar_rows(
        [(d.local_date, d.count, "") for d in data.daily_stats],
        max_day,
        bar_class="bar-fill bar-green",
    )

    hour_cols = []
    for h, cnt in enumerate(data.hourly_counts):
        hp = (cnt / max_hour * 100.0) if max_hour > 0 else 0.0
        hour_cols.append(
            f'<div class="hour-col" title="{h:02d}:00 — {cnt} lượt">'
            f'<div class="hour-bar-wrap"><div class="hour-bar" style="height:{hp:.1f}%"></div></div>'
            f'<span class="hour-lbl">{h:02d}</span></div>'
        )
    hour_chart_html = "\n".join(hour_cols)

    top_row_parts: list[str] = []
    for s in data.action_stats[:25]:
        action_html = f'<span class="pill-action">{esc(s.action)}</span>' if s.action else '<span class="muted">—</span>'
        if s.flag_usage:
            flag_pills = "".join(
                f'<span class="pill-flag">{esc(fl)} <b>×{cnt}</b></span>'
                for fl, cnt in s.flag_usage[:8]
            )
            if len(s.flag_usage) > 8:
                flag_pills += f'<span class="pill-none">+{len(s.flag_usage) - 8}</span>'
        else:
            flag_pills = '<span class="pill-none">không cờ</span>'

        combo_html = ""
        if s.flag_combos:
            combo_items: list[str] = []
            for combo, c_cnt in s.flag_combos:
                c_pct = (c_cnt / s.count * 100.0) if s.count else 0.0
                combo_label = f"{s.label} {' '.join(combo)}" if combo else f"{s.label} (không cờ)"
                combo_items.append(
                    f'<div class="combo-item">'
                    f'<code>{esc(combo_label)}</code>'
                    f'<div class="combo-meta"><span class="combo-track"><span class="combo-fill" style="width:{c_pct:.1f}%"></span></span>'
                    f'<span>{c_cnt} ({c_pct:.0f}%)</span></div></div>'
                )
            combo_html = (
                f'<details class="combo-details">'
                f'<summary>Xem {len(s.flag_combos)} biến thể gọi</summary>'
                f'<div class="combo-list">{"".join(combo_items)}</div></details>'
            )

        top_row_parts.append(
            f"<tr>"
            f'<td><span class="badge-type">{esc(s.cmd_type)}</span></td>'
            f"<td>{action_html}</td>"
            f'<td><div class="flag-wrap">{flag_pills}</div>{combo_html}</td>'
            f'<td class="num"><b>{s.count}</b><div class="sub-muted">{s.pct:.1f}%</div></td>'
            f'<td class="num">{s.ok_count}/{s.error_count}<div class="sub-muted">{s.avg_duration_ms:.0f} ms</div></td>'
            f'<td>{esc(_fmt_epoch_local(s.last_epoch_ms))}<div class="sub-muted">{esc(_fmt_days_ago(s.days_since_last))}</div></td>'
            f"</tr>"
        )
    top_rows = "\n".join(top_row_parts) or '<tr><td colspan="6" class="muted">Chưa có dữ liệu.</td></tr>'

    stale_rows = "\n".join(
        f"<tr><td><code>{esc(s.label)}</code></td><td>{s.count}</td>"
        f"<td>{esc(_fmt_epoch_local(s.last_epoch_ms))}</td><td>{esc(_fmt_days_ago(s.days_since_last))}</td></tr>"
        for s in data.stale_commands[:20]
    ) or '<tr><td colspan="4" class="muted">Chưa có dữ liệu.</td></tr>'

    unused_chips = (
        "".join(f'<span class="chip">{esc(item)}</span>' for item in data.never_used_commands)
        if data.never_used_commands
        else '<span class="muted">Tất cả lệnh hiện có đều đã từng được sử dụng!</span>'
    )

    err_rows = "\n".join(
        f"<tr><td><code>{esc(s.label)}</code></td><td>{s.error_count}/{s.count}</td>"
        f"<td>{esc(_fmt_days_ago(s.days_since_last))}</td></tr>"
        for s in data.error_hotspots[:12]
    )

    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mod CLI Monitor Report</title>
<style>
  :root {{
    --bg: #0f172a; --card: #1e293b; --border: #334155;
    --text: #f1f5f9; --muted: #94a3b8;
    --accent: #38bdf8; --green: #34d399; --amber: #fbbf24; --red: #f87171;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--text); line-height: 1.5; }}
  .wrap {{ max-width: 1120px; margin: 0 auto; padding: 28px 20px 60px; }}
  header {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: 12px; border-bottom: 1px solid var(--border); padding-bottom: 16px; margin-bottom: 24px; }}
  h1 {{ margin: 0; font-size: 1.65rem; letter-spacing: -0.02em; }}
  h2 {{ margin: 0 0 14px; font-size: 1.1rem; color: var(--accent); }}
  .meta {{ color: var(--muted); font-size: 0.88rem; }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 14px; margin-bottom: 22px; }}
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 18px; }}
  .kpi-label {{ color: var(--muted); font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.04em; }}
  .kpi-val {{ font-size: 1.6rem; font-weight: 700; margin-top: 6px; }}
  .kpi-sub {{ color: var(--muted); font-size: 0.8rem; margin-top: 4px; }}
  .grid-2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 18px; margin-bottom: 20px; }}
  .section {{ margin-bottom: 20px; }}
  .bar-row {{ display: grid; grid-template-columns: 150px 1fr 110px; gap: 10px; align-items: center; margin-bottom: 8px; font-size: 0.88rem; }}
  .bar-label {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-family: ui-monospace, Consolas, monospace; }}
  .bar-track {{ height: 10px; background: #0b1220; border-radius: 999px; overflow: hidden; }}
  .bar-fill {{ height: 100%; background: #6366f1; border-radius: 999px; }}
  .bar-cyan {{ background: var(--accent); }}
  .bar-green {{ background: var(--green); }}
  .bar-value {{ text-align: right; color: var(--muted); font-variant-numeric: tabular-nums; }}
  .hours {{ display: grid; grid-template-columns: repeat(24, 1fr); gap: 4px; align-items: end; height: 120px; padding-top: 10px; }}
  .hour-col {{ display: flex; flex-direction: column; align-items: center; height: 100%; }}
  .hour-bar-wrap {{ flex: 1; width: 100%; display: flex; align-items: flex-end; background: #0b1220; border-radius: 4px; overflow: hidden; }}
  .hour-bar {{ width: 100%; background: var(--amber); border-radius: 4px 4px 0 0; min-height: 0; }}
  .hour-lbl {{ font-size: 0.65rem; color: var(--muted); margin-top: 4px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; }}
  th, td {{ text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--border); }}
  th {{ color: var(--muted); font-weight: 600; font-size: 0.78rem; text-transform: uppercase; }}
  code {{ font-family: ui-monospace, Consolas, monospace; background: #0b1220; padding: 2px 6px; border-radius: 5px; font-size: 0.84rem; }}
  .chips {{ display: flex; flex-wrap: wrap; gap: 7px; }}
  .chip {{ font-family: ui-monospace, Consolas, monospace; font-size: 0.78rem; background: #0b1220; border: 1px solid var(--border); padding: 4px 9px; border-radius: 999px; color: var(--muted); }}
  .table-wrap {{ overflow-x: auto; }}
  .num {{ white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .sub-muted {{ color: var(--muted); font-size: 0.76rem; margin-top: 2px; }}
  .badge-type {{ display: inline-block; font-family: ui-monospace, Consolas, monospace; font-size: 0.8rem; font-weight: 600; background: rgba(99, 102, 241, 0.2); border: 1px solid rgba(129, 140, 248, 0.45); color: #c7d2fe; padding: 3px 8px; border-radius: 6px; }}
  .pill-action {{ display: inline-block; font-family: ui-monospace, Consolas, monospace; font-size: 0.8rem; background: #0b1220; border: 1px solid var(--border); color: var(--text); padding: 3px 8px; border-radius: 6px; }}
  .flag-wrap {{ display: flex; flex-wrap: wrap; gap: 5px; align-items: center; }}
  .pill-flag {{ font-family: ui-monospace, Consolas, monospace; font-size: 0.76rem; background: rgba(56, 189, 248, 0.14); border: 1px solid rgba(56, 189, 248, 0.35); color: #7dd3fc; padding: 2px 7px; border-radius: 999px; }}
  .pill-flag b {{ color: #e0f2fe; font-weight: 600; }}
  .pill-none {{ font-size: 0.75rem; color: var(--muted); font-style: italic; }}
  .combo-details {{ margin-top: 6px; }}
  .combo-details summary {{ cursor: pointer; font-size: 0.76rem; color: var(--muted); user-select: none; list-style: none; }}
  .combo-details summary::-webkit-details-marker {{ display: none; }}
  .combo-details summary::before {{ content: "▸ "; color: var(--accent); }}
  .combo-details[open] summary::before {{ content: "▾ "; }}
  .combo-list {{ margin-top: 6px; padding: 8px 10px; background: #0b1220; border: 1px solid var(--border); border-radius: 8px; display: flex; flex-direction: column; gap: 6px; }}
  .combo-item {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; font-size: 0.78rem; }}
  .combo-item code {{ background: transparent; padding: 0; color: var(--text); }}
  .combo-meta {{ display: flex; align-items: center; gap: 8px; color: var(--muted); font-variant-numeric: tabular-nums; white-space: nowrap; }}
  .combo-track {{ width: 56px; height: 6px; background: #1e293b; border-radius: 999px; overflow: hidden; display: inline-block; }}
  .combo-fill {{ display: block; height: 100%; background: var(--accent); border-radius: 999px; }}
  .muted {{ color: var(--muted); }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>Mod CLI Monitor Report</h1>
      <div class="meta">Tệp DB: <code>{esc(data.db_path)}</code> ({esc(_fmt_size(data.db_size_bytes))})</div>
    </div>
    <div class="meta">Tạo lúc: {esc(data.generated_at_iso)}</div>
  </header>

  <div class="kpis">
    <div class="card"><div class="kpi-label">Tổng lượt chạy</div><div class="kpi-val">{data.total_runs}</div><div class="kpi-sub">CLI: {data.cli_runs} · REPL: {data.repl_runs}</div></div>
    <div class="card"><div class="kpi-label">Tỉ lệ thành công</div><div class="kpi-val" style="color:var(--green)">{data.success_rate_pct:.1f}%</div><div class="kpi-sub">OK: {data.ok_count} · Lỗi: {data.error_count} · Invalid: {data.invalid_usage_count}</div></div>
    <div class="card"><div class="kpi-label">Ngày hoạt động</div><div class="kpi-val">{data.active_days}/{data.span_days}</div><div class="kpi-sub">TB {data.avg_runs_per_active_day:.1f} lệnh/ngày</div></div>
    <div class="card"><div class="kpi-label">Độ trễ TB / P95</div><div class="kpi-val">{data.avg_duration_ms:.0f}<span style="font-size:0.9rem;color:var(--muted)"> ms</span></div><div class="kpi-sub">P95: {data.p95_duration_ms:.0f} ms</div></div>
    <div class="card"><div class="kpi-label">Lệnh chưa từng dùng</div><div class="kpi-val" style="color:var(--amber)">{len(data.never_used_commands)}</div><div class="kpi-sub">--info/--help: {data.info_flag_runs} lượt</div></div>
    <div class="card"><div class="kpi-label">Số lần reset</div><div class="kpi-val">{data.reset_count}</div><div class="kpi-sub">{esc(data.last_reset_at) if data.last_reset_at else "Chưa từng reset"}</div></div>
  </div>

  <div class="grid-2">
    <div class="card"><h2>Tần suất theo Type</h2>{type_bars}</div>
    <div class="card"><h2>Tần suất theo Flag</h2>{flag_bars}</div>
  </div>

  <div class="grid-2">
    <div class="card"><h2>Tần suất theo ngày (14 ngày hoạt động gần nhất)</h2>{daily_bars}</div>
    <div class="card"><h2>Phân bố theo giờ trong ngày</h2><div class="hours">{hour_chart_html}</div></div>
  </div>

  <div class="card section">
    <h2>Top lệnh dùng nhiều nhất (type · action · flag)</h2>
    <div class="table-wrap">
      <table><thead><tr><th>Type</th><th>Action</th><th>Flags &amp; Biến thể</th><th>Lượt / %</th><th>OK/Lỗi · TB</th><th>Lần cuối</th></tr></thead><tbody>{top_rows}</tbody></table>
    </div>
  </div>

  <div class="card section">
    <h2>Lệnh lâu nhất chưa đụng đến</h2>
    <table><thead><tr><th>Lệnh</th><th>Tổng lượt</th><th>Lần dùng cuối</th><th>Khoảng nghỉ</th></tr></thead><tbody>{stale_rows}</tbody></table>
  </div>

  <div class="card section">
    <h2>Các lệnh chưa từng sử dụng ({len(data.never_used_commands)} mục)</h2>
    <div class="chips">{unused_chips}</div>
  </div>

  {f'<div class="card section"><h2>Lệnh hay phát sinh lỗi</h2><table><thead><tr><th>Lệnh</th><th>Lỗi / Tổng</th><th>Lần cuối</th></tr></thead><tbody>{err_rows}</tbody></table></div>' if err_rows else ''}
</div>
</body>
</html>
"""


RENDERERS: dict[str, Callable[[MonitorReportData], str]] = {
    "txt": render_txt,
    "md": render_md,
    "html": render_html,
}


def render_report(data: MonitorReportData, fmt: str) -> tuple[str, str]:
    """Trả về `(normalized_format, rendered_content)`."""
    norm = normalize_report_format(fmt)
    return norm, RENDERERS[norm](data)
