#!/usr/bin/env python3
"""
Đồng bộ & kiểm tra drift (read-only) giữa Single Source of Truth (`src/configs/commands.py`),
`src/features/registry.py`, `src/utils/command_handlers.py`, `src/contents/app_features.yml`,
`src/contents/help.txt`, `README.md` và `ARCHITECTURE.md`.

Cách dùng:
  python scripts/sync_command_docs.py --write   # Ghi cập nhật các block được quản lý (idempotent)
  python scripts/sync_command_docs.py --check   # Chỉ kiểm tra drift (read-only), exit 1 nếu lệch
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Iterable, Mapping

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

import yaml  # noqa: E402
from configs import commands as catalog  # noqa: E402
from configs.version import __version__  # noqa: E402
from features.registry import FEATURE_LOADERS  # noqa: E402
from utils.command_handlers import COMMAND_HANDLERS  # noqa: E402

README_BEGIN = "<!-- BEGIN GENERATED COMMAND CATALOG -->"
README_END = "<!-- END GENERATED COMMAND CATALOG -->"
HELP_BEGIN = "# === BEGIN GENERATED COMMAND INDEX ==="
HELP_END = "# === END GENERATED COMMAND INDEX ==="
ARCH_BEGIN = "<!-- BEGIN GENERATED ARCH METRICS -->"
ARCH_END = "<!-- END GENERATED ARCH METRICS -->"
YAML_BEGIN = "# === BEGIN GENERATED CATALOG HEADER ==="
YAML_END = "# === END GENERATED CATALOG HEADER ==="

# Canonical alias dùng chung mục với command gốc trong app_features.yml
YAML_IGNORED_ALIASES: frozenset[str] = frozenset({"ls", "path"})
# Ngoại lệ tường minh cho 2 mục tài liệu root-level (help/version) đặt trong nhóm `print`:
# CHỈ chấp nhận đúng tập alternatives đã khai báo, KHÔNG miễn trừ toàn bộ validation theo ID.
YAML_INFO_ACTION_ALLOWED_ALTS: Mapping[tuple[str, str], frozenset[str]] = {
    ("print", "ACTION 29"): frozenset({"mod", "mod -h"}),
    ("print", "ACTION 29b"): frozenset({"mod -v", "mod --version", "mod version"}),
}
# Ngoại lệ tường minh cho mục tài liệu thô (raw_file): kiểm tra đúng command & raw_file
YAML_RAW_DOC_ALLOWED: Mapping[tuple[str, str], tuple[str, str]] = {
    ("gist", "ACTION 50b"): ("mod gist", "features/gist/README.md"),
}
# Các alternative chéo type được phép tường minh (vẫn kiểm tra ĐẦY ĐỦ invocation_mode & action position)
YAML_CROSS_TYPE_ALIAS_DOCS: Mapping[tuple[str, str], frozenset[str]] = {
    ("open", "ACTION 04d"): frozenset({"skill"}),
    ("keep", "ACTION 46b"): frozenset({"run"}),
    ("aroidkeep", "ACTION 69b"): frozenset({"dev"}),
    ("lock-keyboard", "ACTION 73b"): frozenset({"run"}),
    ("list", "ACTION 67"): frozenset({"ls"}),
}


def _split_top_level_pipes(command_template: str) -> list[str]:
    """Tách các alternatives bởi ký tự `|` ở ngoài cặp ngoặc `()`, `[]`, `<>`."""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in command_template:
        if ch in "([<":
            depth += 1
        elif ch in ")]>":
            depth = max(0, depth - 1)
        elif ch == "|" and depth == 0:
            item = "".join(buf).strip()
            if item:
                parts.append(item)
            buf = []
            continue
        buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _catalog_fingerprint() -> str:
    payload = [
        {
            "name": s.name,
            "order": s.order,
            "aliases": list(s.aliases),
            "invocation_mode": s.invocation_mode,
            "packaged_allowed": s.packaged_allowed,
            "packaged_requires_action": s.packaged_requires_action,
            "actions": [a.name for a in s.actions],
            "extra_known_actions": sorted(s.extra_known_actions),
        }
        for s in sorted(catalog.COMMANDS, key=lambda x: x.name)
    ]
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _count_test_files(repo_root: Path) -> list[str]:
    return sorted(p.name for p in (repo_root / "tests").glob("test_*.py"))


def _count_test_cases(repo_root: Path) -> int:
    total = 0
    for p in (repo_root / "tests").glob("test_*.py"):
        text = p.read_text(encoding="utf-8", errors="replace")
        total += len(re.findall(r"^\s+def (test_[A-Za-z0-9_]+)\s*\(", text, flags=re.M))
    return total


def _format_invocation_label(spec: catalog.CommandSpec) -> str:
    if spec.packaged_requires_action:
        return "optional action (packaged: required)"
    return spec.invocation_mode.replace("_", " ")


def _format_actions_summary(spec: catalog.CommandSpec) -> str:
    names = [a.name for a in spec.actions]
    extra = sorted(a for a in spec.extra_known_actions if a not in names and not a.startswith("<"))
    if names and extra:
        return ", ".join(f"`{a}`" for a in names) + f" (+ aliases: {', '.join(f'`{e}`' for e in extra)})"
    if names:
        return ", ".join(f"`{a}`" for a in names)
    if extra:
        return ", ".join(f"`{e}`" for e in extra)
    return "*(no action)*"


def render_readme_catalog_block(repo_root: Path = REPO_ROOT) -> str:
    test_files = _count_test_files(repo_root)
    test_cases = _count_test_cases(repo_root)
    lines = [
        README_BEGIN,
        f"> **Tự động sinh bởi `scripts/sync_command_docs.py` từ `src/configs/commands.py` — `v{__version__}` · `{len(catalog.COMMANDS)}` canonical types · `{len(FEATURE_LOADERS)}` static lazy loaders · `{len(test_files)}` test files (`{test_cases}` test methods).**",
        "",
        "| Type | Aliases | Invocation | Actions | Packaged | Mô tả |",
        "| :--- | :--- | :--- | :--- | :---: | :--- |",
    ]
    for spec in sorted(catalog.COMMANDS, key=lambda s: s.name):
        aliases_txt = ", ".join(f"`{a}`" for a in spec.aliases) if spec.aliases else "—"
        inv_txt = _format_invocation_label(spec)
        acts_txt = _format_actions_summary(spec)
        pkg_txt = "Yes" if spec.packaged_allowed else "Dev only"
        desc_txt = spec.description.replace("|", "\\|")
        lines.append(f"| `{spec.name}` | {aliases_txt} | `{inv_txt}` | {acts_txt} | {pkg_txt} | {desc_txt} |")
    lines.append(README_END)
    return "\n".join(lines)


def render_help_index_block() -> str:
    lines = [
        HELP_BEGIN,
        f"# Auto-generated from src/configs/commands.py (v{__version__}, {len(catalog.COMMANDS)} types, {len(FEATURE_LOADERS)} loaders)",
    ]
    for spec in sorted(catalog.COMMANDS, key=lambda s: s.name):
        alias_suffix = f" (alias: {', '.join(spec.aliases)})" if spec.aliases else ""
        names = [a.name for a in spec.actions]
        extra = sorted(a for a in spec.extra_known_actions if a not in names and not a.startswith("<"))
        combined = names + extra
        acts = ", ".join(combined) if combined else "(no action)"
        inv_label = "optional_action:packaged_required" if spec.packaged_requires_action else spec.invocation_mode
        lines.append(f"  {spec.name:<15}{alias_suffix} [{inv_label}] : {acts}")
    lines.append(HELP_END)
    return "\n".join(lines)


def render_arch_metrics_block(repo_root: Path = REPO_ROOT) -> str:
    test_files = _count_test_files(repo_root)
    test_cases = _count_test_cases(repo_root)
    main_path = repo_root / "src" / "main.py"
    main_lines = len(main_path.read_text(encoding="utf-8").splitlines()) if main_path.is_file() else 0
    return "\n".join(
        [
            ARCH_BEGIN,
            f"- **Version:** `v{__version__}`",
            f"- **Entry point (`src/main.py`):** `{main_lines}` dòng",
            f"- **Command Catalog (`src/configs/commands.py`):** `{len(catalog.COMMANDS)}` canonical types · `{len(COMMAND_HANDLERS)}` handlers · `{len(FEATURE_LOADERS)}` static lazy loaders",
            f"- **Test Suite (`tests/`):** `{len(test_files)}` test files · `{test_cases}` test methods",
            ARCH_END,
        ]
    )


def render_yaml_header_block() -> str:
    return "\n".join(
        [
            YAML_BEGIN,
            f"# Generated metadata fingerprint from src/configs/commands.py (v{__version__})",
            f"# commands={len(catalog.COMMANDS)} loaders={len(FEATURE_LOADERS)} sha256={_catalog_fingerprint()}",
            YAML_END,
        ]
    )


def _check_markers(content: str, begin: str, end: str, label: str) -> list[str]:
    b_count = content.count(begin)
    e_count = content.count(end)
    if b_count > 1 or e_count > 1:
        return [f"{label} contains duplicate managed markers (begin={b_count}, end={e_count})"]
    if b_count != e_count:
        return [f"{label} has unbalanced managed markers (begin={b_count}, end={e_count})"]
    if b_count == 1 and content.find(end) < content.find(begin):
        return [f"{label} has reversed managed markers (end appears before begin)"]
    return []


def _replace_managed_block(content: str, begin: str, end: str, new_block: str, *, prepend: bool = False) -> str:
    pattern = re.compile(rf"{re.escape(begin)}.*?{re.escape(end)}", re.DOTALL)
    if pattern.search(content):
        return pattern.sub(lambda _m: new_block, content, count=1)
    if prepend:
        return f"{new_block}\n{content}"
    sep = "" if content.endswith("\n") else "\n"
    return f"{content}{sep}\n{new_block}\n"


def _validate_command_alternative(
    alt: str,
    *,
    owner_name: str,
    aid: str,
    target_spec: catalog.CommandSpec,
    is_cross_type: bool,
    covered_tokens: set[str] | None = None,
) -> list[str]:
    """
    Hàm kiểm tra dùng chung cho CẢ owning alternative lẫn cross-type alternative:
    - Áp dụng đầy đủ `invocation_mode` (thiếu action khi `required_action` luôn bị lỗi).
    - Kiểm tra chính xác token tại vị trí action (`toks[2]`), bracket pipe lists và parenthesized alias groups.
    """
    errs: list[str] = []
    if not target_spec.actions:
        return errs

    toks = alt.split()
    label = f"cross-type alias {aid!r} in {owner_name!r} (target {target_spec.name!r})" if is_cross_type else f"action {aid!r} in {owner_name!r}"
    valid_action_tokens = (
        {a.name for a in target_spec.actions}
        | set(target_spec.extra_known_actions)
        | set(target_spec.action_aliases.keys())
    )

    if len(toks) == 2:
        if target_spec.invocation_mode != "optional_action":
            errs.append(f"app_features.yml {label} omits required action token: {alt!r}")
        return errs

    pos2 = toks[2].strip(",").strip()
    pos2_lower = pos2.lower()

    if pos2.startswith("[") and pos2.endswith("]") and "|" in pos2:
        inner_tokens = [x.strip().lower() for x in pos2[1:-1].split("|") if x.strip()]
        if not inner_tokens:
            errs.append(f"app_features.yml {label} has empty action group: {alt!r}")
            return errs
        for sub in inner_tokens:
            if sub not in valid_action_tokens:
                errs.append(f"app_features.yml {label} lists unknown action {sub!r} in {alt!r}")
            elif covered_tokens is not None:
                covered_tokens.add(sub)
        return errs

    is_optional_placeholder = (
        pos2.startswith("[")
        or pos2.startswith("<")
        or (pos2.startswith("-") and pos2_lower not in valid_action_tokens)
    )
    if is_optional_placeholder:
        if target_spec.invocation_mode != "optional_action":
            errs.append(f"app_features.yml {label} has placeholder/flag instead of action: {alt!r}")
        return errs

    if pos2_lower not in valid_action_tokens:
        errs.append(f"app_features.yml {label} has unknown action {pos2_lower!r} at action position: {alt!r}")
        return errs
    if covered_tokens is not None:
        covered_tokens.add(pos2_lower)

    # Hỗ trợ cú pháp alias trong ngoặc ngay sau action chính, vd: `aroid-control (aroid-ctrl | aroid-scrcpy)`
    rest_after_type = " ".join(toks[2:])
    m_alias_group = re.match(r"^[A-Za-z0-9_-]+\s+\(([^)]+)\)", rest_after_type)
    if m_alias_group:
        for sub_raw in m_alias_group.group(1).split("|"):
            sub = sub_raw.strip().lower()
            if not sub:
                continue
            if sub not in valid_action_tokens:
                errs.append(f"app_features.yml {label} lists unknown alias {sub!r} in {alt!r}")
            elif covered_tokens is not None:
                covered_tokens.add(sub)
    return errs


def _check_app_features_yaml(yaml_path: Path) -> list[str]:
    """
    Kiểm tra nghiêm ngặt `src/contents/app_features.yml` ở CẢ mức type VÀ action so với SSOT:
    - Missing / extra / duplicate types.
    - Empty / duplicate action IDs bên trong known types.
    - Empty action lists cho command có khai báo actions trong catalog.
    - Exception entries (`YAML_INFO_ACTION_ALLOWED_ALTS`, `YAML_RAW_DOC_ALLOWED`) chỉ chấp nhận đúng nội dung đã khai báo.
    - Từng alternative (gồm cả cross-type) dùng chung `_validate_command_alternative()` kiểm tra `invocation_mode` và pos-2.
    - Đảm bảo phủ ĐỦ 100% canonical actions trong `spec.actions` (không chấp nhận thiếu action).
    """
    if not yaml_path.is_file():
        return [f"Missing {yaml_path}"]
    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8", errors="replace")) or {}
    types_list = data.get("mod_tool", {}).get("types", [])
    if not isinstance(types_list, list):
        return ["app_features.yml mod_tool.types must be a list"]

    errors: list[str] = []
    seen_types: set[str] = set()
    expected_types = {s.name for s in catalog.COMMANDS if s.name not in YAML_IGNORED_ALIASES}
    valid_type_tokens = {s.name for s in catalog.COMMANDS} | set(catalog.COMMAND_ALIASES.keys())

    for entry in types_list:
        if not isinstance(entry, dict):
            errors.append("app_features.yml contains non-dict entry in mod_tool.types")
            continue
        tname = str(entry.get("name") or "").strip().lower()
        if not tname:
            errors.append("app_features.yml contains type entry with empty name")
            continue
        if tname in seen_types:
            errors.append(f"app_features.yml duplicate type entry: {tname!r}")
        seen_types.add(tname)

        if tname not in valid_type_tokens:
            errors.append(f"app_features.yml unknown extra type: {tname!r}")
            continue

        spec = catalog.resolve_command_spec(tname)
        actions = entry.get("actions") or []
        if not isinstance(actions, list):
            errors.append(f"app_features.yml actions for {tname!r} must be a list")
            continue

        if spec is not None and spec.actions and not actions:
            errors.append(f"app_features.yml command {tname!r} has empty actions list (catalog defines {len(spec.actions)})")
            continue

        seen_ids: set[str] = set()
        covered_tokens: set[str] = set()

        for act in actions:
            if not isinstance(act, dict):
                errors.append(f"app_features.yml non-dict action entry in {tname!r}")
                continue
            aid = str(act.get("id") or "").strip()
            cmd_str = str(act.get("command") or "").strip()
            if not aid:
                errors.append(f"app_features.yml action with empty id in {tname!r}")
            elif aid in seen_ids:
                errors.append(f"app_features.yml duplicate action id {aid!r} in {tname!r}")
            seen_ids.add(aid)
            if not cmd_str:
                errors.append(f"app_features.yml action {aid!r} in {tname!r} has empty command")
                continue

            # R4-A01: Kiểm tra chặt chẽ cấu trúc của info/raw-doc exceptions (không skip vô điều kiện!)
            if (tname, aid) in YAML_INFO_ACTION_ALLOWED_ALTS:
                allowed_alts = YAML_INFO_ACTION_ALLOWED_ALTS[(tname, aid)]
                alts = _split_top_level_pipes(cmd_str)
                if not alts or any(a.strip().lower() not in allowed_alts for a in alts):
                    errors.append(
                        f"app_features.yml info exception {aid!r} in {tname!r} contains unexpected command: {cmd_str!r}"
                    )
                continue

            if (tname, aid) in YAML_RAW_DOC_ALLOWED:
                expected_cmd, expected_raw = YAML_RAW_DOC_ALLOWED[(tname, aid)]
                actual_raw = str(act.get("raw_file") or "").strip()
                if cmd_str.strip().lower() != expected_cmd or actual_raw != expected_raw:
                    errors.append(
                        f"app_features.yml raw-doc exception {aid!r} in {tname!r} mismatch (cmd={cmd_str!r}, raw_file={actual_raw!r})"
                    )
                continue

            allowed_cross_types = YAML_CROSS_TYPE_ALIAS_DOCS.get((tname, aid), frozenset())
            alternatives = _split_top_level_pipes(cmd_str)
            if not alternatives:
                errors.append(f"app_features.yml action {aid!r} in {tname!r} has no command alternatives")
                continue

            for alt in alternatives:
                toks = alt.split()
                if not toks or toks[0].lower() != "mod":
                    errors.append(f"app_features.yml action {aid!r} in {tname!r} has non-mod alternative: {alt!r}")
                    continue
                if len(toks) == 1:
                    errors.append(f"app_features.yml action {aid!r} in {tname!r} is missing command type: {alt!r}")
                    continue

                ct_tok = toks[1].strip("[]<>,").lower()
                alt_spec = catalog.resolve_command_spec(ct_tok)
                if alt_spec is None:
                    errors.append(f"app_features.yml action {aid!r} in {tname!r} references unknown command type: {alt!r}")
                    continue
                if spec is not None and alt_spec != spec and ct_tok != tname:
                    if ct_tok in allowed_cross_types:
                        # R4-A02: Tái sử dụng cùng validator kiểm tra invocation_mode & pos-2 cho cross-type
                        errors.extend(
                            _validate_command_alternative(
                                alt,
                                owner_name=tname,
                                aid=aid,
                                target_spec=alt_spec,
                                is_cross_type=True,
                                covered_tokens=None,
                            )
                        )
                        continue
                    errors.append(f"app_features.yml action {aid!r} in {tname!r} targets wrong command type: {alt!r}")
                    continue

                if spec is not None:
                    errors.extend(
                        _validate_command_alternative(
                            alt,
                            owner_name=tname,
                            aid=aid,
                            target_spec=spec,
                            is_cross_type=False,
                            covered_tokens=covered_tokens,
                        )
                    )

        if spec is not None and spec.actions:
            canon_needed = {a.name for a in spec.actions} - set(spec.action_aliases.keys())
            covered_canon = {spec.action_aliases.get(tok, tok) for tok in covered_tokens}
            missing_canon = sorted(canon_needed - covered_canon)
            if missing_canon:
                errors.append(
                    f"app_features.yml command {tname!r} is missing canonical actions: {missing_canon}"
                )

    for missing in sorted(expected_types - seen_types):
        errors.append(f"app_features.yml missing command type: {missing!r}")

    return errors


def _sync_managed_file(path: Path, begin: str, end: str, block: str, label: str, *, write: bool, prepend: bool = False) -> list[str]:
    if not path.is_file():
        return [f"Missing {path}"]
    cur = path.read_text(encoding="utf-8")
    marker_errs = _check_markers(cur, begin, end, label)
    if marker_errs:
        return marker_errs
    updated = _replace_managed_block(cur, begin, end, block, prepend=prepend)
    if write:
        if updated != cur:
            path.write_text(updated, encoding="utf-8", newline="\n")
        return []
    if updated != cur:
        return [f"{label} managed block is out of sync"]
    return []


def run_sync(
    *,
    write: bool,
    repo_root: Path = REPO_ROOT,
    known_loaders: Iterable[str] | None = None,
    registered_handlers: Iterable[str] | None = None,
) -> list[str]:
    loaders = FEATURE_LOADERS.keys() if known_loaders is None else known_loaders
    handlers = COMMAND_HANDLERS.keys() if registered_handlers is None else registered_handlers
    errors = catalog.validate_command_catalog(
        known_loaders=loaders,
        registered_handlers=handlers,
    )

    errors.extend(
        _sync_managed_file(
            repo_root / "README.md",
            README_BEGIN,
            README_END,
            render_readme_catalog_block(repo_root),
            "README.md",
            write=write,
        )
    )
    errors.extend(
        _sync_managed_file(
            repo_root / "src" / "contents" / "help.txt",
            HELP_BEGIN,
            HELP_END,
            render_help_index_block(),
            "src/contents/help.txt",
            write=write,
        )
    )
    errors.extend(
        _sync_managed_file(
            repo_root / "ARCHITECTURE.md",
            ARCH_BEGIN,
            ARCH_END,
            render_arch_metrics_block(repo_root),
            "ARCHITECTURE.md",
            write=write,
        )
    )
    yaml_path = repo_root / "src" / "contents" / "app_features.yml"
    errors.extend(
        _sync_managed_file(
            yaml_path,
            YAML_BEGIN,
            YAML_END,
            render_yaml_header_block(),
            "src/contents/app_features.yml",
            write=write,
            prepend=True,
        )
    )
    errors.extend(_check_app_features_yaml(yaml_path))
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync or check Mod CLI command metadata docs.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="Update generated command catalog blocks.")
    mode.add_argument("--check", action="store_true", help="Check for metadata/docs drift (read-only).")
    args = parser.parse_args(argv)

    errors = run_sync(write=bool(args.write), repo_root=REPO_ROOT)
    if errors:
        print("DRIFT/VALIDATION ERRORS:")
        for err in errors:
            print(f"  - {err}")
        return 1

    action_label = "Synced" if args.write else "Verified (no drift)"
    print(f"OK: {action_label} — {len(catalog.COMMANDS)} commands, {len(FEATURE_LOADERS)} loaders, v{__version__}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
