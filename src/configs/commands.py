"""
Single Source of Truth (SSOT) cho toàn bộ metadata lệnh công khai của Mod CLI.

Nguyên tắc thiết kế:
- CHỈ chứa metadata thuần túy, projection bất biến và hàm validation.
- KHÔNG import `features.*`, `main`, `interactive_cli`, hay runtime monitor.
- Mọi collection bên trong `CommandSpec`/`ActionSpec` đều được kiểm tra bất biến tại `__post_init__`.
- Chính sách bảo mật default-deny: command/action không khai báo tường minh sẽ KHÔNG được lưu
  vào lịch sử REPL hay allowlist flag của Monitor.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Iterable, Mapping

VALID_INVOCATION_MODES: frozenset[str] = frozenset({"required_action", "optional_action", "no_action"})

# Metadata bảo mật lịch sử REPL tập trung tại SSOT (R1-A01 / C7 / C9 / C17)
HISTORY_DEFAULT_SAFE_ACTION_FLAGS: frozenset[str] = frozenset({"--info", "--des", "--help", "-c", "--code", "--open"})
HISTORY_SAFE_GLOBAL_FLAGS: frozenset[str] = frozenset({"-h", "--help", "-v", "--version", "--info", "--des"})
HISTORY_SENSITIVE_FLAG_NAMES: frozenset[str] = frozenset(
    {
        "-m",
        "--message",
        "--value",
        "--place",
        "--content",
        "--token",
        "--password",
        "--pass",
        "--secret",
        "--api-key",
        "--apikey",
        "--auth",
        "--cookie",
        "--topic",
        "--url",
        "--audio",
        "--title",
    }
)


@dataclass(frozen=True)
class ActionSpec:
    """Khai báo metadata bất biến cho 1 action thuộc command."""

    name: str
    packaged_allowed: bool = True
    history_safe: bool = False
    monitor_flags: frozenset[str] | None = None

    def __post_init__(self) -> None:
        if self.monitor_flags is not None and not isinstance(self.monitor_flags, frozenset):
            raise TypeError(f"ActionSpec.monitor_flags must be frozenset or None, got {type(self.monitor_flags).__name__}")


@dataclass(frozen=True)
class CommandSpec:
    """Khai báo metadata bất biến cho 1 nhóm lệnh (canonical type)."""

    name: str
    description: str
    handler_key: str
    order: int = 0
    aliases: tuple[str, ...] = ()
    actions: tuple[ActionSpec, ...] = ()
    loader_keys: tuple[str, ...] = ()
    invocation_mode: str = "required_action"
    no_action: bool = False
    packaged_allowed: bool = True
    packaged_requires_action: bool = False
    history_safe: bool = False
    history_allowed_flags: frozenset[str] | None = None
    extra_known_actions: frozenset[str] = frozenset()
    history_safe_extra_actions: frozenset[str] = frozenset()
    packaged_excluded_extra_actions: frozenset[str] = frozenset()
    action_aliases: Mapping[str, str] = MappingProxyType({})
    monitor_type_flags: frozenset[str] = frozenset()
    monitor_value_flags: frozenset[str] = frozenset()
    monitor_extra_action_flags: Mapping[str, frozenset[str]] = MappingProxyType({})

    def __post_init__(self) -> None:
        if not isinstance(self.aliases, tuple):
            raise TypeError("CommandSpec.aliases must be tuple")
        if not isinstance(self.actions, tuple):
            raise TypeError("CommandSpec.actions must be tuple")
        if not isinstance(self.loader_keys, tuple):
            raise TypeError("CommandSpec.loader_keys must be tuple")
        for f_name in (
            "extra_known_actions",
            "history_safe_extra_actions",
            "packaged_excluded_extra_actions",
            "monitor_type_flags",
            "monitor_value_flags",
        ):
            val = getattr(self, f_name)
            if not isinstance(val, frozenset):
                raise TypeError(f"CommandSpec.{f_name} must be frozenset, got {type(val).__name__}")
        if self.history_allowed_flags is not None and not isinstance(self.history_allowed_flags, frozenset):
            raise TypeError("CommandSpec.history_allowed_flags must be frozenset or None")
        if not isinstance(self.action_aliases, MappingProxyType):
            raise TypeError("CommandSpec.action_aliases must be MappingProxyType")
        if not isinstance(self.monitor_extra_action_flags, MappingProxyType):
            raise TypeError("CommandSpec.monitor_extra_action_flags must be MappingProxyType")
        for k, v in self.monitor_extra_action_flags.items():
            if not isinstance(v, frozenset):
                raise TypeError(f"CommandSpec.monitor_extra_action_flags[{k!r}] must be frozenset")
        # Defensive immutable copies so mutating a caller's backing dict cannot mutate CommandSpec (R2-A03)
        object.__setattr__(self, "action_aliases", MappingProxyType(dict(self.action_aliases)))
        object.__setattr__(self, "monitor_extra_action_flags", MappingProxyType(dict(self.monitor_extra_action_flags)))


COMMANDS: tuple[CommandSpec, ...] = (
    CommandSpec(
        name='aroidkeep',
        order=20,
        aliases=(),
        description="Giữ màn hình Android luôn sáng khi sạc qua ADB (alias của 'mod dev aroid-keep')",
        handler_key='aroidkeep',
        loader_keys=('dev_cli',),
        invocation_mode='no_action',
        no_action=True,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=True,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--connection', '--serial', '-s')),
        monitor_value_flags=frozenset(('--connection', '--serial', '-s')),
        history_allowed_flags=frozenset(('--des', '--help', '--info')),
    ),
    CommandSpec(
        name='code',
        order=1,
        aliases=(),
        description='Mở các dự án, template, workspace trong IDE',
        handler_key='code',
        loader_keys=('open_main_ws',),
        invocation_mode='optional_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(()),
        monitor_value_flags=frozenset(()),
        actions=(
            ActionSpec(name='ext', packaged_allowed=True, history_safe=True),
            ActionSpec(name='js', packaged_allowed=True, history_safe=True),
            ActionSpec(name='nestjs', packaged_allowed=True, history_safe=True),
            ActionSpec(name='py', packaged_allowed=True, history_safe=True),
            ActionSpec(name='test', packaged_allowed=True, history_safe=True),
            ActionSpec(name='ts', packaged_allowed=True, history_safe=True),
            ActionSpec(name='ts-template', packaged_allowed=True, history_safe=True),
            ActionSpec(name='ws', packaged_allowed=True, history_safe=True),
        ),
    ),
    CommandSpec(
        name='compress',
        order=17,
        aliases=(),
        description='Nén toàn bộ dự án hoặc nén thư mục theo cấu hình JSON',
        handler_key='compress',
        loader_keys=('compress_project',),
        invocation_mode='optional_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=True,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--config-file', '--ignore-file', '-c', '-i')),
        monitor_value_flags=frozenset(('--config-file', '--ignore-file', '-c', '-i')),
        actions=(
            ActionSpec(name='folder', packaged_allowed=True, history_safe=False),
            ActionSpec(name='init-ignore', packaged_allowed=True, history_safe=False),
        ),
    ),
    CommandSpec(
        name='dev',
        order=19,
        aliases=(),
        description='Các công cụ hỗ trợ lập trình viên & kiểm thử thiết bị (Android ADB...)',
        handler_key='dev',
        loader_keys=('dev_cli',),
        invocation_mode='required_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--connection', '--max-size', '--no-audio', '--serial', '-S', '-s', '-w')),
        monitor_value_flags=frozenset(('--connection', '--max-size', '--serial', '-s')),
        actions=(
            ActionSpec(name='aroid-control', packaged_allowed=True, history_safe=True),
            ActionSpec(name='aroid-ctrl', packaged_allowed=True, history_safe=True),
            ActionSpec(name='aroid-keep', packaged_allowed=True, history_safe=True),
            ActionSpec(name='aroid-scrcpy', packaged_allowed=True, history_safe=True),
            ActionSpec(name='aroid-shut', packaged_allowed=True, history_safe=True),
            ActionSpec(name='scrcpy-exit', packaged_allowed=True, history_safe=True),
            ActionSpec(name='scrcpy-quit', packaged_allowed=True, history_safe=True),
        ),
    ),
    CommandSpec(
        name='doctor',
        order=31,
        aliases=(),
        description='Kiểm tra sức khỏe môi trường, dependencies và đồng bộ nội bộ của Mod CLI',
        handler_key='doctor',
        loader_keys=('doctor',),
        invocation_mode='no_action',
        no_action=True,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=True,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--strict', '--verbose')),
        monitor_value_flags=frozenset(()),
        history_allowed_flags=frozenset(('--des', '--help', '--info', '--strict', '--verbose')),
    ),
    CommandSpec(
        name='edit',
        order=8,
        aliases=(),
        description='Mở và chỉnh sửa nhanh cấu hình hoặc profile PowerShell',
        handler_key='edit',
        loader_keys=('edit_to_command', 'mcp_open_config', 'system_print_root_folder'),
        invocation_mode='required_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(('clau-mcp-conf',)),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(()),
        monitor_value_flags=frozenset(()),
        action_aliases=MappingProxyType({'clau-mcp-conf': 'claude-mcp-conf'}),
        actions=(
            ActionSpec(name='agy-mcp-conf', packaged_allowed=True, history_safe=False),
            ActionSpec(name='claude-mcp-conf', packaged_allowed=True, history_safe=False),
            ActionSpec(name='codex-mcp-conf', packaged_allowed=True, history_safe=False),
            ActionSpec(name='note', packaged_allowed=True, history_safe=False),
            ActionSpec(name='ssh', packaged_allowed=True, history_safe=False),
            ActionSpec(name='ssh-conf', packaged_allowed=True, history_safe=False),
            ActionSpec(name='to', packaged_allowed=True, history_safe=False),
        ),
    ),
    CommandSpec(
        name='file',
        order=9,
        aliases=(),
        description='Thao tác xử lý file (create, open, open-src, add-src, rename, delete, keep)',
        handler_key='file',
        loader_keys=('add_source_file', 'create_files_in_folder', 'delete_files', 'keep_files_with_ext', 'open_file', 'rename_files'),
        invocation_mode='required_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(('open-source',)),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--code', '--dir', '--dry-run', '--folder', '--full', '--full-path', '--yes', '-c', '-d', '-y')),
        monitor_value_flags=frozenset(('--dir', '--folder', '-d')),
        action_aliases=MappingProxyType({'open-source': 'open-src'}),
        actions=(
            ActionSpec(name='add-src', packaged_allowed=True, history_safe=False, monitor_flags=frozenset(('--code', '-c'))),
            ActionSpec(name='create', packaged_allowed=True, history_safe=False, monitor_flags=frozenset(('--dir', '--folder', '-d'))),
            ActionSpec(name='delete', packaged_allowed=True, history_safe=False, monitor_flags=frozenset(('--dry-run', '--yes', '-y'))),
            ActionSpec(name='keep', packaged_allowed=True, history_safe=False, monitor_flags=frozenset(('--dry-run', '--yes', '-y'))),
            ActionSpec(name='open', packaged_allowed=True, history_safe=True, monitor_flags=frozenset(('--code', '-c'))),
            ActionSpec(name='open-src', packaged_allowed=True, history_safe=True, monitor_flags=frozenset(('--code', '-c'))),
            ActionSpec(name='rename', packaged_allowed=True, history_safe=False, monitor_flags=frozenset(('--dry-run', '--yes', '-y'))),
        ),
    ),
    CommandSpec(
        name='find',
        order=23,
        aliases=(),
        description='Tìm kiếm file hoặc folder trong project theo tên tối ưu',
        handler_key='find',
        loader_keys=('find_items',),
        invocation_mode='required_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--all', '--depth', '--exact', '--limit', '--name', '-a', '-d', '-e', '-l')),
        monitor_value_flags=frozenset(('--depth', '--limit', '--name', '-d', '-l')),
        actions=(
            ActionSpec(name='file', packaged_allowed=True, history_safe=False),
            ActionSpec(name='folder', packaged_allowed=True, history_safe=False),
        ),
    ),
    CommandSpec(
        name='folder',
        order=10,
        aliases=(),
        description='Thao tác xử lý folder (create, cr-linear, dld-path, init-tree, merge, tree)',
        handler_key='folder',
        loader_keys=('create_folders_in_path', 'create_linear_path', 'init_folder_tree', 'merge_folders', 'print_folder_tree', 'set_download_path_in_chrome'),
        invocation_mode='required_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--content', '--dry-run', '--file', '--folder', '--level', '--lv', '--max', '--yes', '-c', '-d', '-f', '-l', '-y')),
        monitor_value_flags=frozenset(('--content', '--dir', '--file', '--folder', '--level', '--lv', '--max', '-c', '-d', '-f', '-l')),
        actions=(
            ActionSpec(name='cr-linear', packaged_allowed=True, history_safe=False),
            ActionSpec(name='create', packaged_allowed=True, history_safe=False),
            ActionSpec(name='dld-path', packaged_allowed=True, history_safe=False),
            ActionSpec(name='init-tree', packaged_allowed=True, history_safe=False),
            ActionSpec(name='merge', packaged_allowed=True, history_safe=False),
            ActionSpec(name='tree', packaged_allowed=True, history_safe=True),
        ),
    ),
    CommandSpec(
        name='gdrive',
        order=5,
        aliases=(),
        description='Quản lý và đồng bộ Google Drive qua rclone',
        handler_key='gdrive',
        loader_keys=('sync_to_gdrive',),
        invocation_mode='optional_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(('link', 'ls')),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        action_aliases=MappingProxyType({'link': 'url', 'ls': 'list'}),
        monitor_type_flags=frozenset(('--allow-local-fallback', '--asc', '--copy-shortcut-content', '--deep', '--desc', '--dest', '--dry-run', '--fast-list', '--file', '--folder', '--into-dest', '--keep-dir', '--log-file', '--max-transfer', '--no-check', '--no-stop-on-limit', '--notepad', '--noti', '--reconnect', '--remote', '--rename', '--set-default', '--skip-shortcuts', '--sort-size', '--status', '--verbose', '--yes', '-d', '-f', '-n', '-v', '-y')),
        monitor_value_flags=frozenset(('--dest', '--file', '--folder', '--log-file', '--max-transfer', '--noti', '--reconnect', '--remote', '--rename', '--set-default', '-d', '-f')),
        actions=(
            ActionSpec(name='del-fd', packaged_allowed=True, history_safe=False),
            ActionSpec(name='dl', packaged_allowed=True, history_safe=False),
            ActionSpec(name='fd-size', packaged_allowed=True, history_safe=False, monitor_flags=frozenset(('--fast-list', '--remote'))),
            ActionSpec(name='guide', packaged_allowed=True, history_safe=False, monitor_flags=frozenset(('--notepad', '-n'))),
            ActionSpec(name='link', packaged_allowed=True, history_safe=False),
            ActionSpec(name='list', packaged_allowed=True, history_safe=False, monitor_flags=frozenset(('--asc', '--deep', '--desc', '--fast-list', '--file', '--remote', '--sort-size', '-d'))),
            ActionSpec(name='ls', packaged_allowed=True, history_safe=False, monitor_flags=frozenset(('--asc', '--deep', '--desc', '--fast-list', '--file', '--remote', '--sort-size', '-d'))),
            ActionSpec(
                name='backup-data',
                packaged_allowed=True,
                history_safe=False,
                monitor_flags=frozenset(('--allow-local-fallback', '--copy-shortcut-content', '--dry-run', '--fast-list', '--into-dest', '--keep-dir', '--log-file', '--max-transfer', '--no-check', '--no-stop-on-limit', '--noti', '--skip-shortcuts', '--verbose', '--yes', '-v', '-y')),
            ),
            ActionSpec(name='remote', packaged_allowed=True, history_safe=False),
            ActionSpec(name='reset', packaged_allowed=True, history_safe=False),
            ActionSpec(name='setup', packaged_allowed=True, history_safe=False, monitor_flags=frozenset(('--reconnect', '--rename', '--set-default', '--status'))),
            ActionSpec(name='sync', packaged_allowed=True, history_safe=False),
            ActionSpec(name='url', packaged_allowed=True, history_safe=False),
        ),
    ),
    CommandSpec(
        name='gist',
        order=6,
        aliases=(),
        description='Quản lý CRUD và kiểm toán dung lượng GitHub Gist',
        handler_key='gist',
        loader_keys=('gist_cli',),
        invocation_mode='required_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--add', '--all', '--delete', '--desc', '--file', '--limit', '--page', '--placeholder', '--public', '--public-only', '--raw', '--save', '--secret-only', '--yes', '-a', '-y')),
        monitor_value_flags=frozenset(('--desc', '--file', '--limit', '--page', '--placeholder')),
        actions=(
            ActionSpec(name='audit', packaged_allowed=True, history_safe=False),
            ActionSpec(name='create', packaged_allowed=True, history_safe=False),
            ActionSpec(name='delete', packaged_allowed=True, history_safe=False),
            ActionSpec(name='get', packaged_allowed=True, history_safe=False),
            ActionSpec(name='list', packaged_allowed=True, history_safe=False),
            ActionSpec(name='rate', packaged_allowed=True, history_safe=False),
            ActionSpec(name='reset', packaged_allowed=True, history_safe=False),
            ActionSpec(name='update', packaged_allowed=True, history_safe=False),
        ),
    ),
    CommandSpec(
        name='git',
        order=4,
        aliases=(),
        description='Tự động hóa các thao tác Git (commit & push, download, stash, drop, remote)',
        handler_key='git',
        loader_keys=('git_download', 'git_stash', 'system_git'),
        invocation_mode='required_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(('dld-file', 'dld-folder', 'download-file', 'download-folder', 'drop-stash', 'stashes')),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(('stashes', 'drop-stash')),
        monitor_type_flags=frozenset(('--all', '--dest', '--dir', '--message', '--open', '--pick', '--yes', '-a', '-d', '-m', '-p', '-v', '-y')),
        monitor_value_flags=frozenset(('--dest', '--dir', '--message', '-d', '-m')),
        action_aliases=MappingProxyType({'dld-file': 'dl-file', 'dld-folder': 'dl-folder', 'download-file': 'dl-file', 'download-folder': 'dl-folder', 'drop-stash': 'drop', 'stashes': 'stash'}),
        monitor_extra_action_flags=MappingProxyType({'dld-file': frozenset(('--dest', '-d')), 'dld-folder': frozenset(('--dest', '-d')), 'download-file': frozenset(('--dest', '-d')), 'download-folder': frozenset(('--dest', '-d'))}),
        actions=(
            ActionSpec(name='commit', packaged_allowed=False, history_safe=False, monitor_flags=frozenset(('--all', '--message', '--yes', '-a', '-m', '-y'))),
            ActionSpec(name='dl-file', packaged_allowed=True, history_safe=False, monitor_flags=frozenset(('--dest', '-d'))),
            ActionSpec(name='dl-folder', packaged_allowed=True, history_safe=False, monitor_flags=frozenset(('--dest', '-d'))),
            ActionSpec(name='drop', packaged_allowed=False, history_safe=False, monitor_flags=frozenset(('--yes', '-y'))),
            ActionSpec(name='remote', packaged_allowed=False, history_safe=True, monitor_flags=frozenset(('--open', '-v'))),
            ActionSpec(name='stash', packaged_allowed=False, history_safe=True, monitor_flags=frozenset(('--message', '--pick', '-m', '-p'))),
        ),
    ),
    CommandSpec(
        name='keep',
        order=21,
        aliases=(),
        description="Giữ màn hình Windows luôn sáng (alias rút gọn của 'run keep-screen')",
        handler_key='keep',
        loader_keys=('keep_screen',),
        invocation_mode='no_action',
        no_action=True,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=True,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(()),
        monitor_value_flags=frozenset(()),
        history_allowed_flags=frozenset(('--des', '--help', '--info')),
    ),
    CommandSpec(
        name='list',
        order=29,
        aliases=(),
        description='Liệt kê danh sách tất cả các type và action hiện có (hỗ trợ cờ -k/--key)',
        handler_key='list',
        loader_keys=('list_features',),
        invocation_mode='no_action',
        no_action=True,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=True,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--key', '--keyword', '-k')),
        monitor_value_flags=frozenset(('--key', '--keyword', '-k')),
        history_allowed_flags=frozenset(('--des', '--help', '--info')),
    ),
    CommandSpec(
        name='lock-keyboard',
        order=22,
        aliases=(),
        description="Khóa/mở khóa bàn phím tạm thời trên Windows 11 (alias của 'run lock-keyboard')",
        handler_key='lock-keyboard',
        loader_keys=('lock_keyboard',),
        invocation_mode='optional_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(('launchers', 'lock', 'status', 'toggle', 'unlock')),
        history_safe_extra_actions=frozenset(('launchers', 'lock', 'status', 'toggle', 'unlock')),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--foreground', '--timeout')),
        monitor_value_flags=frozenset(('--timeout',)),
        history_allowed_flags=frozenset(('--des', '--help', '--info')),
    ),
    CommandSpec(
        name='ls',
        order=30,
        aliases=(),
        description="Liệt kê danh sách tất cả các type và action hiện có (alias của 'list')",
        handler_key='ls',
        loader_keys=('list_features',),
        invocation_mode='no_action',
        no_action=True,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=True,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--key', '--keyword', '-k')),
        monitor_value_flags=frozenset(('--key', '--keyword', '-k')),
        history_allowed_flags=frozenset(('--des', '--help', '--info')),
    ),
    CommandSpec(
        name='mcp',
        order=13,
        aliases=(),
        description='Thiết lập và copy các thư mục MCP',
        handler_key='mcp',
        loader_keys=('mcp_open_config', 'mcp_set'),
        invocation_mode='required_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(()),
        monitor_value_flags=frozenset(()),
        actions=(
            ActionSpec(name='open-config', packaged_allowed=True, history_safe=True),
            ActionSpec(name='set', packaged_allowed=True, history_safe=False),
        ),
    ),
    CommandSpec(
        name='monitor',
        order=27,
        aliases=(),
        description='Thiết lập, tạm ngưng/tiếp tục, kiểm tra, phân tích và báo cáo lịch sử sử dụng Mod CLI (`mod_monitor.db`)',
        handler_key='monitor',
        loader_keys=('monitor_cli',),
        invocation_mode='required_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--format', '--out', '--yes', '-f', '-o', '-y')),
        monitor_value_flags=frozenset(('--format', '--out', '-f', '-o')),
        actions=(
            ActionSpec(name='file-path', packaged_allowed=True, history_safe=True, monitor_flags=frozenset(())),
            ActionSpec(name='report', packaged_allowed=True, history_safe=True, monitor_flags=frozenset(('--format', '--out', '-f', '-o'))),
            ActionSpec(name='reset', packaged_allowed=True, history_safe=False, monitor_flags=frozenset(('--yes', '-y'))),
            ActionSpec(name='setup', packaged_allowed=True, history_safe=True, monitor_flags=frozenset(())),
            ActionSpec(name='start', packaged_allowed=True, history_safe=True, monitor_flags=frozenset(('--yes', '-y'))),
            ActionSpec(name='stop', packaged_allowed=True, history_safe=True, monitor_flags=frozenset(('--yes', '-y'))),
        ),
    ),
    CommandSpec(
        name='notify',
        order=18,
        aliases=(),
        description='Gửi thông báo qua các kênh ntfy (mặc định), Telegram, Toast...',
        handler_key='notify',
        loader_keys=('notify_cli',),
        invocation_mode='required_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--channel', '--priority', '--tags', '--title', '--topic', '--url')),
        monitor_value_flags=frozenset(('--channel', '--priority', '--tags', '--title', '--topic', '--url')),
        actions=(
            ActionSpec(name='channels', packaged_allowed=True, history_safe=True),
            ActionSpec(name='config', packaged_allowed=True, history_safe=True),
            ActionSpec(name='send', packaged_allowed=True, history_safe=False),
            ActionSpec(name='test', packaged_allowed=True, history_safe=False),
        ),
    ),
    CommandSpec(
        name='open',
        order=0,
        aliases=(),
        description='Mở thư mục dự án, tài nguyên hệ thống hoặc đường dẫn bất kỳ trong Explorer',
        handler_key='open',
        loader_keys=('manage_open_aliases', 'mcp_open_config', 'open_file', 'open_main_ws'),
        invocation_mode='optional_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(('aliases', 'del', 'ls', 'mcps', 'remove', 'skill', 'source-file', 'source-files', 'src-file')),
        history_safe_extra_actions=frozenset(('ls',)),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--browser', '--code', '--file', '-b', '-c', '-f')),
        monitor_value_flags=frozenset(('--browser', '--file', '-b', '-f')),
        action_aliases=MappingProxyType({'aliases': 'list', 'del': 'rm', 'ls': 'list', 'mcps': 'mcp', 'remove': 'rm', 'skill': 'skills', 'source-file': 'src-files', 'source-files': 'src-files', 'src-file': 'src-files'}),
        actions=(
            ActionSpec(name='add', packaged_allowed=True, history_safe=False),
            ActionSpec(name='agy-mcp-conf', packaged_allowed=True, history_safe=True),
            ActionSpec(name='agy-skills', packaged_allowed=True, history_safe=True),
            ActionSpec(name='appdata', packaged_allowed=True, history_safe=True),
            ActionSpec(name='clau-mcp-conf', packaged_allowed=True, history_safe=True),
            ActionSpec(name='clau-skills', packaged_allowed=True, history_safe=True),
            ActionSpec(name='codex-mcp-conf', packaged_allowed=True, history_safe=True),
            ActionSpec(name='codex-skills', packaged_allowed=True, history_safe=True),
            ActionSpec(name='env', packaged_allowed=True, history_safe=True),
            ActionSpec(name='file', packaged_allowed=True, history_safe=False),
            ActionSpec(name='list', packaged_allowed=True, history_safe=True),
            ActionSpec(name='mcp', packaged_allowed=True, history_safe=True),
            ActionSpec(name='rm', packaged_allowed=True, history_safe=False),
            ActionSpec(name='skills', packaged_allowed=True, history_safe=True),
            ActionSpec(name='src-files', packaged_allowed=True, history_safe=True),
            ActionSpec(name='ssh-conf', packaged_allowed=True, history_safe=True),
            ActionSpec(name='ws', packaged_allowed=True, history_safe=True),
        ),
    ),
    CommandSpec(
        name='package',
        order=33,
        aliases=(),
        description='Đóng gói bản Production (PyInstaller, Inno Setup, Portable & Smoke Test) [Dev Mode]',
        handler_key='package',
        loader_keys=('package_cmd',),
        invocation_mode='no_action',
        no_action=True,
        packaged_allowed=False,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--portable-only', '--skip-tests', '--yes', '-y')),
        monitor_value_flags=frozenset(()),
    ),
    CommandSpec(
        name='paths',
        order=24,
        aliases=('path',),
        description='In danh sách các đường dẫn cấu hình tập trung (đọc từ setup-config.json)',
        handler_key='paths',
        loader_keys=('print_paths',),
        invocation_mode='no_action',
        no_action=True,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=True,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--key', '--keyword', '-k')),
        monitor_value_flags=frozenset(('--key', '--keyword', '-k')),
        history_allowed_flags=frozenset(('--des', '--help', '--info')),
    ),
    CommandSpec(
        name='print',
        order=3,
        aliases=(),
        description='In thông tin cấu hình hệ thống, cURL, status, lệnh hữu ích',
        handler_key='print',
        loader_keys=('print_cURL', 'print_os_info', 'print_pc_power', 'print_useful_commands', 'system_print_content', 'system_print_root_folder', 'system_statuses'),
        invocation_mode='required_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--find', '--notepad', '-f', '-n')),
        monitor_value_flags=frozenset(('--find', '-f')),
        actions=(
            ActionSpec(name='curl', packaged_allowed=True, history_safe=True),
            ActionSpec(name='dir', packaged_allowed=True, history_safe=True),
            ActionSpec(name='note', packaged_allowed=True, history_safe=True),
            ActionSpec(name='os', packaged_allowed=True, history_safe=True),
            ActionSpec(name='pc-power', packaged_allowed=True, history_safe=True),
            ActionSpec(name='stts', packaged_allowed=True, history_safe=True),
            ActionSpec(name='ws', packaged_allowed=True, history_safe=True),
        ),
    ),
    CommandSpec(
        name='production',
        order=35,
        aliases=(),
        description='Chạy trọn gói đóng gói & xuất bản GitHub Release tuần tự [Dev Mode]',
        handler_key='production',
        loader_keys=('production_cmd',),
        invocation_mode='no_action',
        no_action=True,
        packaged_allowed=False,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--bump', '--message', '--notes-file', '--skip-tests', '--version', '--yes', '-m', '-y')),
        monitor_value_flags=frozenset(('--bump', '--message', '--notes-file', '--version', '-m')),
    ),
    CommandSpec(
        name='prompt',
        order=15,
        aliases=(),
        description='Quản lý, tìm kiếm, thêm mới và copy nhanh thư viện prompt từ prompts.txt',
        handler_key='prompt',
        loader_keys=('prompt_cli',),
        invocation_mode='required_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--inline', '--key', '--keyword', '--place', '--value', '-k')),
        monitor_value_flags=frozenset(('--key', '--keyword', '--place', '--value', '-k')),
        actions=(
            ActionSpec(name='add', packaged_allowed=True, history_safe=False, monitor_flags=frozenset(('--key', '--place', '--value', '-k'))),
            ActionSpec(name='copy', packaged_allowed=True, history_safe=False, monitor_flags=frozenset(('--key', '--place', '--value', '-k'))),
            ActionSpec(name='edit', packaged_allowed=True, history_safe=False, monitor_flags=frozenset(('--inline', '--key', '-k'))),
            ActionSpec(name='list', packaged_allowed=True, history_safe=True, monitor_flags=frozenset(('--key', '--keyword', '-k'))),
            ActionSpec(name='ls', packaged_allowed=True, history_safe=True, monitor_flags=frozenset(('--key', '--keyword', '-k'))),
            ActionSpec(name='open', packaged_allowed=True, history_safe=True, monitor_flags=frozenset(())),
            ActionSpec(name='print', packaged_allowed=True, history_safe=True, monitor_flags=frozenset(('--key', '-k'))),
            ActionSpec(name='seek', packaged_allowed=True, history_safe=False, monitor_flags=frozenset(('--key', '--keyword', '-k'))),
        ),
    ),
    CommandSpec(
        name='proxy',
        order=12,
        aliases=(),
        description='Kiểm tra kết nối và tính hợp lệ của proxy',
        handler_key='proxy',
        loader_keys=('test_proxy',),
        invocation_mode='required_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--protocol',)),
        monitor_value_flags=frozenset(('--protocol',)),
        actions=(
            ActionSpec(name='test', packaged_allowed=True, history_safe=False),
        ),
    ),
    CommandSpec(
        name='publish',
        order=34,
        aliases=(),
        description='Commit, gắn tag SemVer & phát hành GitHub Release [Dev Mode]',
        handler_key='publish',
        loader_keys=('publish_cmd',),
        invocation_mode='no_action',
        no_action=True,
        packaged_allowed=False,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--bump', '--message', '--no-assets', '--notes-file', '--version', '--yes', '-m', '-y')),
        monitor_value_flags=frozenset(('--bump', '--message', '--notes-file', '--version', '-m')),
    ),
    CommandSpec(
        name='py',
        order=7,
        aliases=(),
        description='Thiết lập môi trường ảo Python (venv) cho dự án',
        handler_key='py',
        loader_keys=('setup_venv_in_project',),
        invocation_mode='required_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(()),
        monitor_value_flags=frozenset(()),
        actions=(
            ActionSpec(name='env', packaged_allowed=True, history_safe=True),
        ),
    ),
    CommandSpec(
        name='run',
        order=2,
        aliases=(),
        description='Thực thi các script tiện ích (unikey, gen-qr, keep-awake...)',
        handler_key='run',
        loader_keys=('gen_qr_image', 'keep_screen', 'keep_server_awake', 'lock_keyboard', 'srt_count_line'),
        invocation_mode='required_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--foreground', '--interval', '--timeout', '-i')),
        monitor_value_flags=frozenset(('--interval', '--timeout', '-i')),
        actions=(
            ActionSpec(name='gen-qr', packaged_allowed=True, history_safe=False),
            ActionSpec(name='keep-awake', packaged_allowed=True, history_safe=False),
            ActionSpec(name='keep-screen', packaged_allowed=True, history_safe=True),
            ActionSpec(name='lock-keyboard', packaged_allowed=True, history_safe=False),
            ActionSpec(name='srt-count-line', packaged_allowed=True, history_safe=False),
            ActionSpec(name='unikey', packaged_allowed=True, history_safe=True),
        ),
    ),
    CommandSpec(
        name='seek',
        order=28,
        aliases=(),
        description='Tìm kiếm các nhóm lệnh (type) và hành động (action) kèm ý nghĩa theo từ khóa',
        handler_key='seek',
        loader_keys=('seek_features',),
        invocation_mode='no_action',
        no_action=True,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(()),
        monitor_value_flags=frozenset(()),
    ),
    CommandSpec(
        name='setup-config',
        order=26,
        aliases=(),
        description='Thiết lập & quản lý cấu hình đường dẫn, API tokens lưu trong setup-config.json',
        handler_key='setup-config',
        loader_keys=('setup_config_cli',),
        invocation_mode='optional_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(('env', 'list', 'ls', 'paths', 'secret')),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--create', '--key', '--keyword', '--mkdir', '--yes', '-c', '-k', '-m', '-y')),
        monitor_value_flags=frozenset(('--key', '--keyword', '-k')),
        actions=(
            ActionSpec(name='edit', packaged_allowed=True, history_safe=False),
            ActionSpec(name='path', packaged_allowed=True, history_safe=True),
            ActionSpec(name='reset', packaged_allowed=True, history_safe=False),
            ActionSpec(name='secrets', packaged_allowed=True, history_safe=False),
            ActionSpec(name='set', packaged_allowed=True, history_safe=False),
            ActionSpec(name='show', packaged_allowed=True, history_safe=True),
            ActionSpec(name='unset', packaged_allowed=True, history_safe=False),
            ActionSpec(name='wizard', packaged_allowed=True, history_safe=False),
        ),
    ),
    CommandSpec(
        name='skill',
        order=14,
        aliases=(),
        description='Thiết lập, thêm mới và quản lý các thư mục Skill AI từ kho lưu trữ',
        handler_key='skill',
        loader_keys=('skill_add', 'skill_git_commit', 'skill_import', 'skill_invocation', 'skill_list', 'skill_remove', 'skill_set'),
        invocation_mode='required_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--agent', '--ai', '--cat', '--category', '--code', '--filter', '--from-ai', '--include-agent', '--key', '--keyword', '--llm', '--message', '--prj', '--project', '--to-folder', '-c', '-f', '-k', '-m', '-p')),
        monitor_value_flags=frozenset(('--agent', '--ai', '--cat', '--category', '--filter', '--from-ai', '--key', '--keyword', '--llm', '--message', '--prj', '--project', '--to-folder', '-c', '-f', '-k', '-m', '-p')),
        action_aliases=MappingProxyType({'commit': 'git-commit', 'list-prj': 'list-project', 'ls': 'list', 'ls-prj': 'list-project', 'ls-project': 'list-project', 'off-invo': 'off-invocation', 'on-invo': 'on-invocation', 'p': 'project', 'prj': 'project', 'rm': 'remove', 'search': 'find'}),
        actions=(
            ActionSpec(name='add', packaged_allowed=True, history_safe=False),
            ActionSpec(name='commit', packaged_allowed=True, history_safe=False),
            ActionSpec(name='find', packaged_allowed=True, history_safe=False),
            ActionSpec(name='git-commit', packaged_allowed=True, history_safe=False),
            ActionSpec(name='import', packaged_allowed=True, history_safe=False),
            ActionSpec(name='list', packaged_allowed=True, history_safe=True),
            ActionSpec(name='list-project', packaged_allowed=True, history_safe=True),
            ActionSpec(name='list-prj', packaged_allowed=True, history_safe=True),
            ActionSpec(name='ls', packaged_allowed=True, history_safe=True),
            ActionSpec(name='ls-prj', packaged_allowed=True, history_safe=True),
            ActionSpec(name='ls-project', packaged_allowed=True, history_safe=True),
            ActionSpec(name='off-invo', packaged_allowed=True, history_safe=False),
            ActionSpec(name='off-invocation', packaged_allowed=True, history_safe=False),
            ActionSpec(name='on-invo', packaged_allowed=True, history_safe=False),
            ActionSpec(name='on-invocation', packaged_allowed=True, history_safe=False),
            ActionSpec(name='open', packaged_allowed=True, history_safe=True),
            ActionSpec(name='p', packaged_allowed=True, history_safe=False),
            ActionSpec(name='prj', packaged_allowed=True, history_safe=False),
            ActionSpec(name='project', packaged_allowed=True, history_safe=False),
            ActionSpec(name='remove', packaged_allowed=True, history_safe=False),
            ActionSpec(name='rm', packaged_allowed=True, history_safe=False),
            ActionSpec(name='search', packaged_allowed=True, history_safe=False),
            ActionSpec(name='set', packaged_allowed=True, history_safe=False),
        ),
    ),
    CommandSpec(
        name='toast',
        order=16,
        aliases=(),
        description='Gửi Windows Toast notification kèm âm thanh tùy chỉnh',
        handler_key='toast',
        loader_keys=('send_toast',),
        invocation_mode='optional_action',
        no_action=False,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(('--syntax',)),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--audio', '--syntax')),
        monitor_value_flags=frozenset(('--audio',)),
        monitor_extra_action_flags=MappingProxyType({'<message>': frozenset(('--audio',))}),
        actions=(
            ActionSpec(name='--syntax', packaged_allowed=True, history_safe=False, monitor_flags=frozenset(('--syntax',))),
        ),
    ),
    CommandSpec(
        name='tunnel',
        order=11,
        aliases=(),
        description='Mở Cloudflare Quick Tunnel cho cổng cục bộ',
        handler_key='tunnel',
        loader_keys=('cloudflared_wrapper',),
        invocation_mode='optional_action',
        no_action=True,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(()),
        monitor_value_flags=frozenset(()),
    ),
    CommandSpec(
        name='update',
        order=32,
        aliases=(),
        description='Kiểm tra bản phát hành mới nhất trên GitHub Releases, đối chiếu SHA-256 và cập nhật Mod CLI',
        handler_key='update',
        loader_keys=('update_cli',),
        invocation_mode='no_action',
        no_action=True,
        packaged_allowed=True,
        packaged_requires_action=False,
        history_safe=False,
        extra_known_actions=frozenset(()),
        history_safe_extra_actions=frozenset(()),
        packaged_excluded_extra_actions=frozenset(()),
        monitor_type_flags=frozenset(('--check', '--dir', '--force', '--installer', '--portable', '--silent', '--yes', '-y')),
        monitor_value_flags=frozenset(('--dir',)),
        history_allowed_flags=frozenset(('--check', '--des', '--help', '--info')),
    ),
)

# Các entry phụ trợ không có CommandSpec riêng (vd: alias `path` hoặc lệnh built-in `version`).
_EXTRA_HISTORY_SAFE_NO_ACTION_TYPES: frozenset[str] = frozenset(('path', 'version'))
_EXTRA_MONITOR_NO_ACTION_TYPES: frozenset[str] = frozenset(('path',))

# Projections bất biến dẫn xuất hoàn toàn từ COMMANDS (SSOT).
COMMAND_SPECS_BY_CANONICAL: Mapping[str, CommandSpec] = MappingProxyType(
    {spec.name: spec for spec in COMMANDS}
)

COMMAND_ALIASES: Mapping[str, str] = MappingProxyType(
    {alias: spec.name for spec in COMMANDS for alias in spec.aliases}
)

COMMANDS_BY_NAME: Mapping[str, CommandSpec] = MappingProxyType(
    {
        **{spec.name: spec for spec in COMMANDS},
        **{alias: spec for spec in COMMANDS for alias in spec.aliases},
    }
)

def _build_valid_types() -> tuple[str, ...]:
    items: list[str] = []
    for spec in sorted(COMMANDS, key=lambda s: (s.order, s.name)):
        items.append(spec.name)
        items.extend(spec.aliases)
    return tuple(items)

VALID_TYPES: tuple[str, ...] = _build_valid_types()

TYPE_ACTION_MAP: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {spec.name: tuple(act.name for act in spec.actions) for spec in COMMANDS}
)

TYPE_DESCRIPTIONS: Mapping[str, str] = MappingProxyType(
    {spec.name: spec.description for spec in COMMANDS}
)

NO_ACTION_TYPES: frozenset[str] = frozenset(
    {spec.name for spec in COMMANDS if spec.no_action} | _EXTRA_MONITOR_NO_ACTION_TYPES
)

EXTRA_KNOWN_ACTIONS: Mapping[str, frozenset[str]] = MappingProxyType(
    {spec.name: spec.extra_known_actions for spec in COMMANDS if spec.extra_known_actions}
)

HISTORY_SAFE_NO_ACTION_TYPES: frozenset[str] = frozenset(
    {spec.name for spec in COMMANDS if spec.history_safe} | _EXTRA_HISTORY_SAFE_NO_ACTION_TYPES
)

HISTORY_ALLOWED_FLAGS_BY_COMMAND: Mapping[str, frozenset[str]] = MappingProxyType(
    {spec.name: spec.history_allowed_flags for spec in COMMANDS if spec.history_allowed_flags is not None}
)

HISTORY_SAFE_ACTIONS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        spec.name: frozenset(
            {act.name for act in spec.actions if act.history_safe} | spec.history_safe_extra_actions
        )
        for spec in COMMANDS
        if any(act.history_safe for act in spec.actions) or spec.history_safe_extra_actions
    }
)

MONITOR_TYPE_FLAG_ALLOWLIST: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        **{spec.name: spec.monitor_type_flags for spec in COMMANDS},
        **{alias: spec.monitor_type_flags for spec in COMMANDS for alias in spec.aliases},
    }
)

MONITOR_ACTION_FLAG_ALLOWLIST: Mapping[tuple[str, str], frozenset[str]] = MappingProxyType(
    {
        **{
            (spec.name, act.name): act.monitor_flags
            for spec in COMMANDS
            for act in spec.actions
            if act.monitor_flags is not None
        },
        **{
            (spec.name, act_name): flags
            for spec in COMMANDS
            for act_name, flags in spec.monitor_extra_action_flags.items()
        },
    }
)

MONITOR_VALUE_BEARING_FLAGS_BY_TYPE: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        **{spec.name: spec.monitor_value_flags for spec in COMMANDS if spec.monitor_value_flags},
        **{alias: spec.monitor_value_flags for spec in COMMANDS for alias in spec.aliases if spec.monitor_value_flags},
    }
)

PACKAGED_EXCLUDED_TYPES: frozenset[str] = frozenset(
    spec.name for spec in COMMANDS if not spec.packaged_allowed
)

PACKAGED_EXCLUDED_ACTIONS_BY_TYPE: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        spec.name: frozenset(
            {act.name for act in spec.actions if not act.packaged_allowed} | spec.packaged_excluded_extra_actions
        )
        for spec in COMMANDS
        if any(not act.packaged_allowed for act in spec.actions) or spec.packaged_excluded_extra_actions
    }
)


def resolve_command_spec(raw_type: str) -> CommandSpec | None:
    """Resolve tên lệnh hoặc alias thành `CommandSpec` canonical."""
    return COMMANDS_BY_NAME.get((raw_type or "").strip().lower())


def get_command_loaders() -> frozenset[str]:
    """Trả về tập hợp toàn bộ feature loader keys được khai báo trong catalog."""
    return frozenset(key for spec in COMMANDS for key in spec.loader_keys)


def validate_command_catalog(
    commands: Iterable[CommandSpec] = COMMANDS,
    *,
    known_loaders: Iterable[str] | None = None,
    registered_handlers: Iterable[str] | None = None,
) -> list[str]:
    """
    Kiểm tra nghiêm ngặt tính nhất quán của command catalog (R1-A03 / C8).
    Trả về danh sách lỗi (rỗng nếu hợp lệ).
    """
    errors: list[str] = []
    seen_names: set[str] = set()
    seen_aliases: dict[str, str] = {}
    canonical_handlers: set[str] = set()

    cmds = tuple(commands)
    loader_set = set(known_loaders) if known_loaders is not None else None

    for spec in cmds:
        raw_name = spec.name
        cname = raw_name.strip().lower()
        if not cname or raw_name != cname or any(ch.isspace() for ch in raw_name):
            errors.append(f"Invalid canonical command name: {raw_name!r}")
        if cname in seen_names:
            errors.append(f"Duplicate canonical command name: {cname!r}")
        seen_names.add(cname)
        canonical_handlers.add(spec.handler_key)

        if spec.invocation_mode not in VALID_INVOCATION_MODES:
            errors.append(f"Invalid invocation_mode {spec.invocation_mode!r} on command {cname!r}")

        seen_acts: set[str] = set()
        for act in spec.actions:
            aname = act.name.strip().lower()
            if not aname or act.name != aname or any(ch.isspace() for ch in act.name):
                errors.append(f"Invalid action name {act.name!r} in command {cname!r}")
            if aname in seen_acts:
                errors.append(f"Duplicate action {aname!r} in command {cname!r}")
            seen_acts.add(aname)

        all_known_acts = seen_acts | set(spec.extra_known_actions)

        if spec.no_action and spec.actions:
            errors.append(f"Command {cname!r} marked no_action=True must not declare actions")

        if spec.invocation_mode == "no_action" and spec.actions:
            errors.append(f"Command {cname!r} with invocation_mode='no_action' must not declare actions")

        if spec.invocation_mode == "required_action" and not spec.actions:
            errors.append(f"Command {cname!r} with invocation_mode='required_action' must declare at least one action")

        for extra_k in spec.extra_known_actions:
            if not extra_k or extra_k != extra_k.strip().lower() or any(ch.isspace() for ch in extra_k):
                errors.append(f"Invalid extra_known_actions entry {extra_k!r} in {cname!r}")

        for pkg_ex in spec.packaged_excluded_extra_actions:
            if pkg_ex not in all_known_acts:
                errors.append(f"packaged_excluded_extra_actions references unknown action {pkg_ex!r} in {cname!r}")

        for extra_h in spec.history_safe_extra_actions:
            if extra_h not in all_known_acts:
                errors.append(f"history_safe_extra_actions references unknown action {extra_h!r} in {cname!r}")

        for extra_m in spec.monitor_extra_action_flags:
            if extra_m not in all_known_acts and extra_m != "<message>":
                errors.append(f"monitor_extra_action_flags references unknown action {extra_m!r} in {cname!r}")

        for alias_name, target_act in spec.action_aliases.items():
            if not alias_name or alias_name != alias_name.strip().lower() or any(ch.isspace() for ch in alias_name):
                errors.append(f"Invalid action alias {alias_name!r} in command {cname!r}")
            if target_act not in seen_acts:
                errors.append(f"Action alias {alias_name!r} targets unknown action {target_act!r} in {cname!r}")

        if loader_set is not None:
            for lk in spec.loader_keys:
                if lk not in loader_set:
                    errors.append(f"Unknown loader_key {lk!r} referenced by command {cname!r}")

    for spec in cmds:
        for alias in spec.aliases:
            al = alias.strip().lower()
            if not al or alias != al or any(ch.isspace() for ch in alias):
                errors.append(f"Invalid command alias {alias!r} on {spec.name!r}")
                continue
            if al in seen_names:
                errors.append(f"Alias collision: {al!r} on {spec.name!r} collides with canonical command")
            elif al in seen_aliases:
                errors.append(
                    f"Alias collision: {al!r} duplicated on {seen_aliases[al]!r} and {spec.name!r}"
                )
            else:
                seen_aliases[al] = spec.name

    if registered_handlers is not None:
        handler_set = set(registered_handlers)
        missing = sorted(canonical_handlers - handler_set)
        extra = sorted(handler_set - canonical_handlers)
        for m in missing:
            errors.append(f"Missing handler for command handler_key: {m!r}")
        for x in extra:
            errors.append(f"Extra unregistered handler not in catalog: {x!r}")

    return errors
