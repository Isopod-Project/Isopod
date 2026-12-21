"""Live player permission synchronization tracking and reconciliation (#224).

Separates persisted player permissions (users.json, access files, docker-compose.yml)
from live synchronization on a running Java (RCON) or Bedrock (send-command) server.
Failed or timed-out live commands are recorded so the dashboard never presents a failed
change as fully applied, and can safely retry or reconcile on the next restart.
"""
from datetime import datetime, timezone
import re
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from . import bedrock, bedrock_users, players

META_KEY = "user_permission_sync"

STATUS_APPLIED = "applied"
STATUS_SAVED_STOPPED = "saved_stopped"
STATUS_RESTART_REQUIRED = "restart_required"
STATUS_PENDING_RETRY = "pending_retry"

# RCON outputs that still represent a failure even if rcon-cli exits 0.
_JAVA_ERROR_RE = re.compile(
    r"^(could not|failed to|error\b|unable to|cannot\b|you do not have permission|unknown\b)",
    re.IGNORECASE,
)

# Bedrock console / send-command outputs that indicate a command was rejected.
_BEDROCK_ERROR_RE = re.compile(
    r"(no targets matched|could not|syntax error|unknown command|failed to|invalid\b|unable to|error:)",
    re.IGNORECASE,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dedupe(commands: Iterable[str]) -> List[str]:
    seen = set()
    result = []
    for cmd in commands:
        if cmd and cmd not in seen:
            seen.add(cmd)
            result.append(cmd)
    return result


def evaluate_java_result(command: str, ok: bool, output: str) -> Tuple[bool, str]:
    """Classify a Java RCON permission command result.

    Treats idempotent "already in desired state" replies from Minecraft as success,
    and treats errors, non-zero exit codes, and timeouts as failures.
    """
    text = (output or "").strip()
    lower = text.lower()
    if ok:
        if _JAVA_ERROR_RE.search(text):
            return False, text
        return True, text

    # players.rcon marks "Nothing changed..." as False, which is right for one-shot
    # moderation actions, but for declarative op/deop sync it means the target state
    # is already active on the live server.
    if lower.startswith("nothing changed"):
        if command.startswith("op ") and "already is an operator" in lower:
            return True, text
        if command.startswith("deop ") and "not an operator" in lower:
            return True, text
    if command == "whitelist on" and "already turned on" in lower:
        return True, text
    if command == "whitelist off" and "already turned off" in lower:
        return True, text
    return False, text or "RCON command failed."


def evaluate_bedrock_result(command: str, ok: bool, output: str) -> Tuple[bool, str]:
    """Classify a Bedrock send-command permission result."""
    text = (output or "").strip()
    if not ok:
        return False, text or "Bedrock command failed."
    if text and _BEDROCK_ERROR_RE.search(text):
        return False, text
    return True, text


def run_java_commands(
    path: str,
    commands: List[str],
    runner: Optional[Callable[[str, str], Tuple[bool, str]]] = None,
) -> List[dict]:
    """Execute Java live permission commands and return failure records."""
    exec_fn = runner or players.rcon
    failures: List[dict] = []
    for cmd in _dedupe(commands):
        raw_ok, raw_out = exec_fn(path, cmd)
        ok, detail = evaluate_java_result(cmd, raw_ok, raw_out)
        if not ok:
            failures.append({"command": cmd, "error": detail})
    return failures


def run_bedrock_commands(
    path: str,
    commands: List[str],
    runner: Optional[Callable[[str, str], Tuple[bool, str]]] = None,
) -> List[dict]:
    """Execute Bedrock live permission commands and return failure records."""
    exec_fn = runner or bedrock.send_command
    failures: List[dict] = []
    for cmd in _dedupe(commands):
        raw_ok, raw_out = exec_fn(path, cmd)
        ok, detail = evaluate_bedrock_result(cmd, raw_ok, raw_out)
        if not ok:
            failures.append({"command": cmd, "error": detail})
    return failures


def java_commands_for_save(
    old_ops: Iterable[str],
    ops_names: List[str],
    wl_enabled: Optional[bool],
    prior_pending: Optional[Iterable[str]] = None,
) -> List[str]:
    """Build live RCON commands for a Java save, carrying forward any still-relevant pending deops."""
    commands: List[str] = []
    if wl_enabled is not None:
        commands.append(f"whitelist {'on' if wl_enabled else 'off'}")
    if wl_enabled is not False:
        commands.append("whitelist reload")

    new_ops_lower = {n.lower() for n in ops_names}
    deop_targets: Dict[str, str] = {}
    for name in old_ops:
        if name and name.lower() not in new_ops_lower:
            deop_targets.setdefault(name.lower(), name)
    for cmd in prior_pending or ():
        if cmd.startswith("deop "):
            target = cmd[5:].strip()
            if target and target.lower() not in new_ops_lower:
                deop_targets.setdefault(target.lower(), target)

    for name in deop_targets.values():
        commands.append(f"deop {name}")
    for name in ops_names:
        commands.append(f"op {name}")
    return _dedupe(commands)


def java_commands_for_reconcile(
    users: List[dict],
    wl_enabled: bool,
    prior_pending: Optional[Iterable[str]] = None,
) -> List[str]:
    """Build idempotent RCON reconciliation commands from saved Java users and pending sync state."""
    ops_names = [
        u["name"] for u in users
        if u.get("name") and u.get("active", True) and (u.get("is_op") or (u.get("level") or 0) > 0)
    ]
    return java_commands_for_save([], ops_names, wl_enabled, prior_pending=prior_pending)


def _bedrock_cmd_target(command: str) -> Tuple[str, str]:
    """Return (verb, gamertag) for a quoted Bedrock permission command."""
    for prefix in ("allowlist remove ", "allowlist add ", "deop ", "op "):
        if command.startswith(prefix):
            target = command[len(prefix):].strip()
            if len(target) >= 2 and target[0] == '"' and target[-1] == '"':
                target = target[1:-1]
            return prefix.strip(), target
    return "", ""


def bedrock_commands_with_pending(
    new_commands: List[str],
    users: List[dict],
    prior_pending: Optional[Iterable[str]] = None,
) -> List[str]:
    """Combine newly required Bedrock commands with prior pending ones that still match saved users."""
    allowed_lower = {u["name"].lower() for u in bedrock_users.allowed(users)}
    op_lower = {u["name"].lower() for u in bedrock_users.operators(users)}
    kept_prior: List[str] = []
    for cmd in prior_pending or ():
        verb, target = _bedrock_cmd_target(cmd)
        key = target.lower()
        if not key:
            continue
        if verb == "allowlist add" and key in allowed_lower:
            kept_prior.append(cmd)
        elif verb == "allowlist remove" and key not in allowed_lower:
            kept_prior.append(cmd)
        elif verb == "op" and key in op_lower:
            kept_prior.append(cmd)
        elif verb == "deop" and key not in op_lower:
            kept_prior.append(cmd)
    return _dedupe(kept_prior + list(new_commands))


def bedrock_commands_for_reconcile(
    users: List[dict],
    prior_pending: Optional[Iterable[str]] = None,
) -> List[str]:
    """Build Bedrock reconciliation commands from pending commands and current saved allowlist/ops."""
    reconcile = bedrock_commands_with_pending([], users, prior_pending=prior_pending)
    for u in bedrock_users.allowed(users):
        reconcile.append(f'allowlist add "{u["name"]}"')
    for u in bedrock_users.operators(users):
        reconcile.append(f'op "{u["name"]}"')
    return _dedupe(reconcile)


def build_sync_state(
    *,
    running: bool,
    failures: List[dict],
    restart_only: bool = False,
    restart_reason: Optional[str] = None,
    is_bedrock: bool = False,
    removed_op_xuids: Optional[Iterable[str]] = None,
) -> dict:
    """Create the API/persisted live_sync object describing saved vs live permission state."""
    removed_xuids = sorted({str(x) for x in (removed_op_xuids or ()) if bedrock_users.is_xuid(str(x))})
    if not running:
        return {
            "status": STATUS_SAVED_STOPPED,
            "saved": True,
            "applied_live": False,
            "retry_recommended": False,
            "restart_required": False,
            "restart_only": False,
            "summary": "Permissions saved. They will apply the next time the server starts.",
            "failed_commands": [],
            "pending_commands": [],
            "removed_op_xuids": [],
            "updated_at": _now_iso(),
        }

    if failures:
        first = failures[0]
        count = len(failures)
        if count == 1:
            detail = f"{first['command']}: {first['error']}"
            summary = (
                f"Permissions were saved, but live sync failed ({detail}). "
                "Retry live sync or restart the server to apply them."
            )
        else:
            summary = (
                f"Permissions were saved, but {count} live sync commands failed "
                f"(first: {first['command']}: {first['error']}). "
                "Retry live sync or restart the server to apply them."
            )
        return {
            "status": STATUS_PENDING_RETRY,
            "saved": True,
            "applied_live": False,
            "retry_recommended": True,
            "restart_required": True,
            "restart_only": bool(restart_only),
            "summary": summary,
            "failed_commands": failures,
            "pending_commands": [f["command"] for f in failures],
            "removed_op_xuids": removed_xuids,
            "updated_at": _now_iso(),
        }

    if restart_only:
        summary = restart_reason or (
            "Allowlist and operators saved. Restart the server to apply the allowlist on/off change."
            if is_bedrock
            else "Permissions saved. Restart the server to apply all changes."
        )
        return {
            "status": STATUS_RESTART_REQUIRED,
            "saved": True,
            "applied_live": False,
            "retry_recommended": False,
            "restart_required": True,
            "restart_only": True,
            "summary": summary,
            "failed_commands": [],
            "pending_commands": [],
            "removed_op_xuids": removed_xuids,
            "updated_at": _now_iso(),
        }

    return {
        "status": STATUS_APPLIED,
        "saved": True,
        "applied_live": True,
        "retry_recommended": False,
        "restart_required": False,
        "restart_only": False,
        "summary": "Permissions saved and applied to the running server.",
        "failed_commands": [],
        "pending_commands": [],
        "removed_op_xuids": [],
        "updated_at": _now_iso(),
    }


def meta_value(sync_state: dict) -> Optional[dict]:
    """Return what should be persisted in instance metadata (None when fully synced or stopped)."""
    if sync_state.get("status") in (STATUS_PENDING_RETRY, STATUS_RESTART_REQUIRED):
        return sync_state
    return None
