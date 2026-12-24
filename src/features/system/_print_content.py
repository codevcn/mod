import os
import re
import sys
from pathlib import Path

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from configs.build_profile import is_packaged_mode
from configs.commands import COMMANDS, PACKAGED_EXCLUDED_ACTIONS_BY_TYPE, PACKAGED_EXCLUDED_TYPES
from configs.paths import CONTENTS_FOLDER
from configs.version import __version__
from features.registry import FEATURE_LOADERS
from utils.errors import ModCLIError, handle_cli_error

_HELP_BEGIN = "# === BEGIN GENERATED COMMAND INDEX ==="
_HELP_END = "# === END GENERATED COMMAND INDEX ==="


def _render_packaged_help_index() -> str:
    allowed_cmds = [s for s in sorted(COMMANDS, key=lambda x: x.name) if s.packaged_allowed]
    lines = [
        _HELP_BEGIN,
        f"# Auto-generated from src/configs/commands.py (v{__version__}, {len(allowed_cmds)} packaged types, {len(FEATURE_LOADERS)} loaders)",
    ]
    for spec in allowed_cmds:
        alias_suffix = f" (alias: {', '.join(spec.aliases)})" if spec.aliases else ""
        names = [a.name for a in spec.actions]
        extra = sorted(a for a in spec.extra_known_actions if a not in names and not a.startswith("<"))
        excluded_acts = PACKAGED_EXCLUDED_ACTIONS_BY_TYPE.get(spec.name, frozenset())
        combined = [a for a in (names + extra) if a.lower() not in excluded_acts]
        acts = ", ".join(combined) if combined else "(no action)"
        inv_label = "required_action" if spec.packaged_requires_action else spec.invocation_mode
        lines.append(f"  {spec.name:<15}{alias_suffix} [{inv_label}] : {acts}")
    lines.append(_HELP_END)
    return "\n".join(lines)


def _filter_help_for_packaged_mode(content: str) -> str:
    """Ẩn toàn bộ dev-only types/actions khỏi `help.txt` khi chạy ở Packaged Mode."""
    excluded_types = set(PACKAGED_EXCLUDED_TYPES)
    excluded_git_actions = set(PACKAGED_EXCLUDED_ACTIONS_BY_TYPE.get("git", ()))
    out_lines: list[str] = []
    section = ""
    current_type = ""
    skip_section_type = False
    skip_action_entry = False

    lines = content.splitlines()
    for line in lines:
        stripped = line.strip()
        if stripped == _HELP_BEGIN:
            section = "generated_index"
            out_lines.append(_render_packaged_help_index())
            continue
        if section == "generated_index":
            if stripped == _HELP_END:
                section = ""
            continue
        if stripped == "# Available types:":
            section = "types"
            out_lines.append(line)
            continue
        if stripped == "# Available actions:":
            section = "actions"
            current_type = ""
            skip_section_type = False
            skip_action_entry = False
            out_lines.append(line)
            continue
        if stripped == "# Example:":
            section = "examples"
            skip_section_type = False
            skip_action_entry = False
            out_lines.append(line)
            continue

        if section == "types":
            m = re.match(r"^([A-Za-z0-9_-]+)\s*:", stripped)
            if m and m.group(1).lower() in excluded_types:
                continue
        elif section == "actions":
            hdr = re.match(r"^##\s*([A-Za-z0-9_-]+)", stripped)
            if hdr:
                current_type = hdr.group(1).lower()
                skip_section_type = current_type in excluded_types
                skip_action_entry = False
                if skip_section_type:
                    continue
            elif skip_section_type:
                continue
            elif current_type == "git":
                if line.startswith("   ") and not line.startswith("                  "):
                    act_tok = stripped.split()[0].lower() if stripped else ""
                    skip_action_entry = act_tok in excluded_git_actions
                if skip_action_entry:
                    continue
            elif current_type == "compress" and stripped.startswith("(no action)"):
                continue
        elif section == "examples":
            if any(f"mod git {a}" in stripped for a in excluded_git_actions):
                continue
            if stripped.startswith('The command `mod compress` will compress current project'):
                continue
        out_lines.append(line)
    return "\n".join(out_lines) + ("\n" if content.endswith("\n") else "")


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if len(args) < 1 or not args[0].strip():
        handle_cli_error(
            ModCLIError(
                title="Thiếu tên tệp nội dung",
                reason="Không có tên tệp nội dung nào được truyền vào `_print_content.py`.",
                suggestion="Truyền tên tệp hợp lệ trong `src/contents/` (ví dụ: `help.txt`).",
            )
        )

    content_filename = args[0].strip()
    help_file = f"{CONTENTS_FOLDER}/{content_filename}"

    try:
        with open(help_file, "r", encoding="utf-8") as f:
            content = f.read()
        if content_filename == "help.txt" and is_packaged_mode():
            content = _filter_help_for_packaged_mode(content)
        print(content)
    except Exception as e:
        handle_cli_error(
            ModCLIError(
                title="Không thể đọc tệp nội dung",
                reason=f"Đọc tệp `{help_file}` thất bại.",
                suggestion="Kiểm tra lại sự tồn tại và quyền truy cập của tệp trong `src/contents/`.",
                details=str(e),
            )
        )


if __name__ == "__main__":
    main()
