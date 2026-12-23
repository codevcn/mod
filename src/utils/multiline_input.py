#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
multiline_input.py - Trình nhập liệu nhiều dòng tương tác dùng chung trên Windows Console.

Hỗ trợ:
- Nhấn Enter để xuống dòng (tự động xử lý CRLF khi dán khối nhiều dòng).
- Nhấn Backspace ở đầu dòng để xóa dòng trống hoặc gộp dòng hiện tại lên cuối dòng phía trên.
- Nhấn Delete ở cuối dòng để gộp dòng phía dưới lên dòng hiện tại.
- Điều hướng tự do giữa các dòng bằng ↑ ↓ ← →, Home, End, Ctrl+U.
- Manual line wrap theo độ rộng hiển thị & viewport trượt theo chiều cao terminal để tránh lệch con trỏ.
- Kết thúc bằng `/end` trên một dòng riêng rồi nhấn Enter; hủy bỏ bằng `/quit`, Ctrl+C hoặc Ctrl+D.
- Fallback sang `input()` khi stdin/stdout không phải interactive TTY hoặc không chạy trên Windows.
"""

from __future__ import annotations

import os
import shutil
import sys
from typing import Callable
import unicodedata

GRAY = "\033[90m"
RESET = "\033[0m"


def _enable_windows_ansi() -> None:
    if sys.platform.startswith("win") and sys.stdout is not None and getattr(sys.stdout, "isatty", lambda: False)():
        os.system("")


def is_interactive_tty() -> bool:
    return (
        sys.platform.startswith("win")
        and sys.stdin is not None
        and sys.stdin.isatty()
        and sys.stdout is not None
        and sys.stdout.isatty()
    )


class MultiLineBuffer:
    """Bộ đệm chỉnh sửa văn bản nhiều dòng hỗ trợ xóa/gộp ngược lên dòng phía trên."""

    def __init__(
        self,
        initial_lines: list[str] | None = None,
        *,
        initial_row: int | None = None,
        initial_col: int | None = None,
    ) -> None:
        self.lines: list[str] = list(initial_lines) if initial_lines else [""]
        if initial_row is None:
            self.row = len(self.lines) - 1
        else:
            self.row = max(0, min(initial_row, len(self.lines) - 1))

        if initial_col is None:
            self.col = len(self.lines[self.row])
        else:
            self.col = max(0, min(initial_col, len(self.lines[self.row])))

    def insert_char(self, ch: str) -> None:
        text = "    " if ch == "\t" else ch
        cur = self.lines[self.row]
        self.lines[self.row] = cur[: self.col] + text + cur[self.col :]
        self.col += len(text)

    def newline(self) -> None:
        cur = self.lines[self.row]
        left = cur[: self.col]
        right = cur[self.col :]
        self.lines[self.row] = left
        self.lines.insert(self.row + 1, right)
        self.row += 1
        self.col = 0

    def backspace(self) -> None:
        if self.col > 0:
            cur = self.lines[self.row]
            self.lines[self.row] = cur[: self.col - 1] + cur[self.col :]
            self.col -= 1
        elif self.row > 0:
            prev_len = len(self.lines[self.row - 1])
            self.lines[self.row - 1] += self.lines[self.row]
            self.lines.pop(self.row)
            self.row -= 1
            self.col = prev_len

    def delete(self) -> None:
        cur = self.lines[self.row]
        if self.col < len(cur):
            self.lines[self.row] = cur[: self.col] + cur[self.col + 1 :]
        elif self.row < len(self.lines) - 1:
            self.lines[self.row] = cur + self.lines.pop(self.row + 1)

    def delete_current_line(self) -> None:
        if len(self.lines) == 1:
            self.lines[0] = ""
            self.col = 0
        elif self.lines[self.row]:
            self.lines[self.row] = ""
            self.col = 0
        else:
            self.lines.pop(self.row)
            if self.row > 0:
                self.row -= 1
                self.col = len(self.lines[self.row])
            else:
                self.col = 0

    def move_left(self) -> None:
        if self.col > 0:
            self.col -= 1
        elif self.row > 0:
            self.row -= 1
            self.col = len(self.lines[self.row])

    def move_right(self) -> None:
        if self.col < len(self.lines[self.row]):
            self.col += 1
        elif self.row < len(self.lines) - 1:
            self.row += 1
            self.col = 0

    def move_up(self) -> None:
        if self.row > 0:
            self.row -= 1
            self.col = min(self.col, len(self.lines[self.row]))

    def move_down(self) -> None:
        if self.row < len(self.lines) - 1:
            self.row += 1
            self.col = min(self.col, len(self.lines[self.row]))

    def move_home(self) -> None:
        self.col = 0

    def move_end(self) -> None:
        self.col = len(self.lines[self.row])

    def current_line_command(self) -> str:
        return self.lines[self.row].strip().lower()

    def is_at_end_boundary(self) -> bool:
        return all(not line.strip() for line in self.lines[self.row + 1 :])

    def content_before_current_line(self) -> str:
        return "\n".join(self.lines[: self.row])


def char_width(ch: str) -> int:
    """Tính độ rộng hiển thị gần đúng của 1 ký tự trong Windows Terminal / PowerShell."""
    if not ch:
        return 0
    cat = unicodedata.category(ch)
    if cat in ("Mn", "Me", "Cf"):
        return 0
    ea = unicodedata.east_asian_width(ch)
    if ea in ("W", "F"):
        return 2
    return 1


def layout_logical_line(
    text: str,
    prefix_w: int,
    wrap_w: int,
    cursor_col: int | None = None,
) -> tuple[list[str], int, int]:
    """
    Tự xuống dòng (manual wrap) theo đúng độ rộng hiển thị <= wrap_w để tránh lệch con trỏ
    do deferred wrap khác nhau giữa Windows Terminal và conhost.exe.
    """
    content_w = max(8, wrap_w - prefix_w)
    chunks: list[str] = []
    cur_chars: list[str] = []
    cur_w = 0
    cursor_vr = 0
    cursor_vc = prefix_w

    for idx, ch in enumerate(text):
        cw = char_width(ch)
        if cur_chars and cur_w + cw > content_w:
            chunks.append("".join(cur_chars))
            cur_chars = []
            cur_w = 0
        if cursor_col is not None and idx == cursor_col:
            cursor_vr = len(chunks)
            cursor_vc = prefix_w + cur_w
        cur_chars.append(ch)
        cur_w += cw

    if cursor_col is not None and cursor_col >= len(text):
        cursor_vr = len(chunks)
        cursor_vc = prefix_w + cur_w

    chunks.append("".join(cur_chars))
    return chunks, cursor_vr, cursor_vc


def render_editor_frame(
    buf: MultiLineBuffer,
    prev_cursor_vrow: int,
    *,
    term_cols: int,
    term_rows: int,
    clear_only: bool = False,
) -> tuple[str, int]:
    """Tạo frame ANSI duy nhất để vẽ lại editor gọn gàng trong viewport hiện tại."""
    parts: list[str] = []
    if prev_cursor_vrow > 0:
        parts.append(f"\033[{prev_cursor_vrow}A")
    parts.append("\r\033[J")

    if clear_only:
        return "".join(parts), 0

    wrap_w = max(24, term_cols - 2)
    max_view_rows = max(4, term_rows - 3)
    gutter_w = max(3, len(str(len(buf.lines))))
    prefix_w = gutter_w + 3  # "<digits> │ "

    def _layout_idx(idx: int) -> tuple[list[str], int, int]:
        c_col = buf.col if idx == buf.row else None
        return layout_logical_line(buf.lines[idx], prefix_w, wrap_w, c_col)

    # Mở rộng viewport quanh dòng con trỏ để không bao giờ vượt quá chiều cao cửa sổ terminal
    start_idx = buf.row
    end_idx = buf.row
    cached: dict[int, tuple[list[str], int, int]] = {buf.row: _layout_idx(buf.row)}
    used_rows = len(cached[buf.row][0])

    while True:
        expanded = False
        if start_idx > 0:
            cand = start_idx - 1
            cand_layout = _layout_idx(cand)
            extra_rows = len(cand_layout[0])
            top_reserve = 1 if cand > 0 else 0
            bot_reserve = 1 if end_idx < len(buf.lines) - 1 else 0
            if used_rows + extra_rows + top_reserve + bot_reserve <= max_view_rows:
                cached[cand] = cand_layout
                start_idx = cand
                used_rows += extra_rows
                expanded = True

        if end_idx < len(buf.lines) - 1:
            cand = end_idx + 1
            cand_layout = _layout_idx(cand)
            extra_rows = len(cand_layout[0])
            top_reserve = 1 if start_idx > 0 else 0
            bot_reserve = 1 if cand < len(buf.lines) - 1 else 0
            if used_rows + extra_rows + top_reserve + bot_reserve <= max_view_rows:
                cached[cand] = cand_layout
                end_idx = cand
                used_rows += extra_rows
                expanded = True

        if not expanded:
            break

    rendered_rows: list[str] = []
    cursor_vrow = 0
    cursor_vcol = prefix_w

    if start_idx > 0:
        rendered_rows.append(f"{GRAY}  ... (↑ {start_idx} dòng phía trên){RESET}")

    cont_prefix = f"{GRAY}{' ' * gutter_w} · {RESET}"
    for idx in range(start_idx, end_idx + 1):
        chunks, line_cvr, line_cvc = cached[idx]
        if idx == buf.row:
            cursor_vrow = len(rendered_rows) + line_cvr
            cursor_vcol = line_cvc
        line_prefix = f"{GRAY}{idx + 1:>{gutter_w}} │ {RESET}"
        for chunk_idx, chunk in enumerate(chunks):
            p = line_prefix if chunk_idx == 0 else cont_prefix
            rendered_rows.append(f"{p}{chunk}")

    remaining_below = len(buf.lines) - 1 - end_idx
    if remaining_below > 0:
        rendered_rows.append(f"{GRAY}  ... (↓ {remaining_below} dòng phía dưới){RESET}")

    parts.append("\033[?25l")
    parts.append("\r\n".join(rendered_rows))

    last_vrow = max(0, len(rendered_rows) - 1)
    move_up = last_vrow - cursor_vrow
    if move_up > 0:
        parts.append(f"\033[{move_up}A")
    parts.append("\r")
    if cursor_vcol > 0:
        parts.append(f"\033[{cursor_vcol}C")
    parts.append("\033[?25h")

    return "".join(parts), cursor_vrow


def _handle_ansi_escape_seq(seq: str, buf: MultiLineBuffer) -> None:
    if seq == "A":
        buf.move_up()
    elif seq == "B":
        buf.move_down()
    elif seq == "C":
        buf.move_right()
    elif seq == "D":
        buf.move_left()
    elif seq in ("H", "1~", "7~"):
        buf.move_home()
    elif seq in ("F", "4~", "8~"):
        buf.move_end()
    elif seq == "3~":
        buf.delete()


def _drain_pending_keys(msvcrt_mod) -> None:
    while msvcrt_mod.kbhit():
        msvcrt_mod.getwch()


def _read_multiline_fallback(
    *,
    end_command: str = "/end",
    quit_command: str = "/quit",
    line_reject_check: Callable[[str], str | None] | None = None,
) -> str | None:
    """Fallback dùng input() khi stdin/stdout không phải interactive TTY hoặc không chạy trên Windows."""
    lines: list[str] = []
    line_no = 1
    end_lower = end_command.lower()
    quit_lower = quit_command.lower()

    while True:
        try:
            line = input(f"{GRAY}{line_no:>3} │ {RESET}")
        except (KeyboardInterrupt, EOFError):
            print()
            return None

        cmd = line.strip().lower()
        if cmd == quit_lower:
            return None
        if cmd == end_lower:
            return "\n".join(lines)

        if line_reject_check is not None:
            warning = line_reject_check(line)
            if warning:
                print(warning)
                continue

        lines.append(line)
        line_no += 1


def read_multiline_input(
    *,
    initial_lines: list[str] | None = None,
    initial_row: int | None = None,
    end_command: str = "/end",
    quit_command: str = "/quit",
    line_reject_check: Callable[[str], str | None] | None = None,
    echo_on_finish: bool = True,
) -> str | None:
    """
    Đọc văn bản nhiều dòng trên Windows Console bằng msvcrt.getwch().
    Cho phép di chuyển tự do và xóa/gộp ngược qua nhiều dòng.
    Trả về None nếu người dùng hủy (`quit_command`, `Ctrl+C`, `Ctrl+D`, EOF).
    """
    if not is_interactive_tty():
        return _read_multiline_fallback(
            end_command=end_command,
            quit_command=quit_command,
            line_reject_check=line_reject_check,
        )

    _enable_windows_ansi()
    import msvcrt

    end_lower = end_command.lower()
    quit_lower = quit_command.lower()
    buf = MultiLineBuffer(initial_lines=initial_lines, initial_row=initial_row)
    prev_cursor_vrow = 0
    last_was_cr = False

    def _redraw(clear_only: bool = False) -> None:
        nonlocal prev_cursor_vrow
        term_size = shutil.get_terminal_size((80, 24))
        frame, prev_cursor_vrow = render_editor_frame(
            buf,
            prev_cursor_vrow,
            term_cols=term_size.columns,
            term_rows=term_size.lines,
            clear_only=clear_only,
        )
        sys.stdout.write(frame)
        sys.stdout.flush()

    def _finish_clean(text: str | None) -> str | None:
        _drain_pending_keys(msvcrt)
        _redraw(clear_only=True)
        if text is not None and echo_on_finish:
            final_lines = text.split("\n") if text else []
            gutter_w = max(3, len(str(len(final_lines) or 1)))
            for idx, line in enumerate(final_lines, 1):
                print(f"{GRAY}{idx:>{gutter_w}} │ {RESET}{line}")
        return text

    try:
        _redraw()
        while True:
            ch = msvcrt.getwch()
            pending: list[str] = [ch]
            while msvcrt.kbhit():
                pending.append(msvcrt.getwch())

            i = 0
            while i < len(pending):
                cur = pending[i]
                i += 1

                # Tránh tạo dòng trống kép khi dán chuỗi CRLF (\r\n)
                if cur == "\n" and last_was_cr:
                    last_was_cr = False
                    continue
                last_was_cr = False

                if cur in ("\x03", "\x04"):  # Ctrl+C / Ctrl+D
                    return _finish_clean(None)

                if cur in ("\r", "\n"):
                    if cur == "\r":
                        last_was_cr = True
                    cmd = buf.current_line_command()
                    if cmd == quit_lower:
                        return _finish_clean(None)
                    if cmd == end_lower and buf.is_at_end_boundary():
                        return _finish_clean(buf.content_before_current_line())
                    buf.newline()
                    continue

                if cur in ("\x08", "\x7f"):  # Backspace (gồm xóa/gộp ngược lên dòng trên)
                    buf.backspace()
                    continue

                if cur == "\x15":  # Ctrl+U: xóa nhanh dòng hiện tại
                    buf.delete_current_line()
                    continue

                if cur in ("\x00", "\xe0"):  # Phím đặc biệt trên Windows
                    if i < len(pending):
                        sc = pending[i]
                        i += 1
                    else:
                        sc = msvcrt.getwch()

                    if sc in ("H", "\x48"):  # Up
                        buf.move_up()
                    elif sc in ("P", "\x50"):  # Down
                        buf.move_down()
                    elif sc in ("K", "\x4B"):  # Left
                        buf.move_left()
                    elif sc in ("M", "\x4D"):  # Right
                        buf.move_right()
                    elif sc in ("G", "\x47"):  # Home
                        buf.move_home()
                    elif sc in ("O", "\x4F"):  # End
                        buf.move_end()
                    elif sc in ("S", "\x53"):  # Delete
                        buf.delete()
                    continue

                if cur == "\x1b":  # ANSI escape sequence / bracketed paste
                    if i < len(pending) and pending[i] == "[":
                        i += 1
                        seq_chars: list[str] = []
                        while i < len(pending):
                            ec = pending[i]
                            i += 1
                            seq_chars.append(ec)
                            if ec.isalpha() or ec == "~":
                                break
                        seq = "".join(seq_chars)
                        if seq == "200~":
                            # Dán nội dung trong bracketed paste: đọc cho tới \x1b[201~
                            while True:
                                if i >= len(pending):
                                    pending.append(msvcrt.getwch())
                                pc = pending[i]
                                i += 1
                                if pc == "\x1b":
                                    while len(pending) - i < 5:
                                        pending.append(msvcrt.getwch())
                                    if "".join(pending[i : i + 5]) == "[201~":
                                        i += 5
                                        break
                                if pc == "\n" and last_was_cr:
                                    last_was_cr = False
                                    continue
                                last_was_cr = False
                                if pc in ("\r", "\n"):
                                    if pc == "\r":
                                        last_was_cr = True
                                    cmd = buf.current_line_command()
                                    if cmd == quit_lower:
                                        return _finish_clean(None)
                                    if cmd == end_lower and buf.is_at_end_boundary():
                                        return _finish_clean(buf.content_before_current_line())
                                    buf.newline()
                                elif pc == "\t" or pc.isprintable():
                                    buf.insert_char(pc)
                        elif seq != "201~":
                            _handle_ansi_escape_seq(seq, buf)
                    # Esc đơn lẻ: giữ nguyên nội dung để tránh vô tình mất dữ liệu đã nhập
                    continue

                if cur == "\t" or cur.isprintable():
                    buf.insert_char(cur)

            _redraw()
    except KeyboardInterrupt:
        return _finish_clean(None)
    finally:
        try:
            sys.stdout.write("\033[?25h")
            sys.stdout.flush()
        except Exception:
            pass
