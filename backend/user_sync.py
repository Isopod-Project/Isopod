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
    r"(?:^|\b)(?:an\s+)?(?:unexpected|internal)\s+error\b"
    r"|error\s+occurred"
    r"|^error\b|\berror:"
    r"|\b(?:could not|couldn't|failed to|command failed|unable to|cannot|can't)\b"
    r"|\b(?:do not|don't|no)\s+have\s+permission\b|\bpermission denied\b"
    r"|\b(?:unknown command|unknown or incomplete command)\b|^unknown\b"
    r"|\b(?:incorrect argument|syntax error|invalid argument|invalid command|invalid syntax)\b"
    r"|\b(?:no player was found|that player does not exist|player not found|no targets matched)\b"
    r"|\bexception\b",
    re.IGNORECASE,
)

# Java RCON replies that explicitly confirm a permission command succeeded or was already in state.
_JAVA_SUCCESS_RE = re.compile(
    r"^(made .+ (?:a server operator|no longer a server operator)"
    r"|opped\b|de-?opped\b"
    r"|reloaded the whitelist"
    r"|whitelist is (?:now |already )?turned (?:on|off)"
    r"|turned (?:on|off) the whitelist"
    r"|nothing changed\.\s+the player (?:already is an operator|is already an operator|is not an operator))",
    re.IGNORECASE,
)

# Bedrock console replies that indicate a command was rejected or errored.
_BEDROCK_ERROR_RE = re.compile(
    r"(?:^|\b)(?:an\s+)?(?:unexpected|internal)\s+error\b"
    r"|error\s+occurred"
    r"|^error\b|\berror:"
    r"|\b(?:no targets matched|could not|couldn't|syntax error|unknown command|failed to|command failed|invalid\b|unable to|permission denied|do not have permission|exception)\b",
    re.IGNORECASE,
)

_BEDROCK_OFFLINE_RE = re.compile(r"\b(?:no targets matched|no player was found)\b", re.IGNORECASE)

OUTCOME_OK = "ok"
OUTCOME_RESTART_REQUIRED = "restart_required"
OUTCOME_FAILED = "failed"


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


def _dedupe_names(names: Iterable[str]) -> List[str]:
    seen = set()
    result = []
    for name in names:
        cleaned = str(name or "").strip()
        key = cleaned.lower()
        if cleaned and key not in seen:
            seen.add(key)
            result.append(cleaned)
    return result


def evaluate_java_result(command: str, ok: bool, output: str) -> Tuple[bool, str]:
    """Classify a Java RCON permission command result.

    Treats idempotent "already in desired state" replies from Minecraft as success,
    and treats errors, non-zero exit codes, unexpected/internal errors, and timeouts as failures.
    """
    text = (output or "").strip()
    lower = text.lower()
    if ok:
        if _JAVA_SUCCESS_RE.search(text):
            return True, text
        if _JAVA_ERROR_RE.search(text):
            return False, text
        return True, text

    # players.rcon marks "Nothing changed..." as False, which is right for one-shot
    # moderation actions, but for declarative op/deop sync it means the target state
    # is already active on the live server.
    if lower.startswith("nothing changed"):
        if command.startswith("op ") and ("already is an operator" in lower or "is already an operator" in lower):
            return True, text
        if command.startswith("deop ") and "not an operator" in lower:
            return True, text
    if command == "whitelist on" and "already turned on" in lower:
        return True, text
    if command == "whitelist off" and "already turned off" in lower:
        return True, text
    return False, text or "RCON command failed."


def classify_bedrock_result(command: str, ok: bool, output: str) -> Tuple[str, str]:
    """Classify a Bedrock run_command permission result using real BDS log replies.

    Returns (outcome, detail) where outcome is OUTCOME_OK, OUTCOME_RESTART_REQUIRED
    (for offline op/deop targets that BDS cannot update live), or OUTCOME_FAILED.
    """
    text = (output or "").strip()
    if not ok:
        return OUTCOME_FAILED, text or "Bedrock command failed."
    if not text:
        return OUTCOME_FAILED, "The server didn't confirm the command in its log."

    verb, _ = _bedrock_cmd_target(command)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    lower_lines = [line.lower() for line in lines]

    if verb == "allowlist add":
        if any("added to allowlist" in line or "already in allowlist" in line for line in lower_lines):
            return OUTCOME_OK, text
        return OUTCOME_FAILED, text

    if verb == "allowlist remove":
        if any("removed from allowlist" in line or "not in allowlist" in line for line in lower_lines):
            return OUTCOME_OK, text
        return OUTCOME_FAILED, text

    if verb == "op":
        if any(
            line.startswith("opped:") or line.startswith("opped ") or "already op or higher" in line or "already an operator" in line
            for line in lower_lines
        ):
            return OUTCOME_OK, text
        if any(_BEDROCK_OFFLINE_RE.search(line) for line in lines):
            return OUTCOME_RESTART_REQUIRED, "Player is offline; restart the server to apply operator changes."
        return OUTCOME_FAILED, text

    if verb == "deop":
        if any(
            line.startswith("de-opped:") or line.startswith("de-opped ") or line.startswith("deopped")
            or "revoked operator" in line or "already not op" in line or "not an operator" in line
            for line in lower_lines
        ):
            return OUTCOME_OK, text
        if any(_BEDROCK_OFFLINE_RE.search(line) for line in lines):
            return OUTCOME_RESTART_REQUIRED, "Player is offline; restart the server to apply operator changes."
        return OUTCOME_FAILED, text

    if _BEDROCK_ERROR_RE.search(text):
        return OUTCOME_FAILED, text
    return OUTCOME_OK, text


def evaluate_bedrock_result(command: str, ok: bool, output: str) -> Tuple[bool, str]:
    """Return (succeeded_live, detail) for a Bedrock permission command result."""
    outcome, detail = classify_bedrock_result(command, ok, output)
    return outcome == OUTCOME_OK, detail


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
) -> Tuple[List[dict], List[dict]]:
    """Execute Bedrock live permission commands via run_command and return (failures, restart_required_cmds)."""
    exec_fn = runner or bedrock.run_command
    failures: List[dict] = []
    restart_needed: List[dict] = []
    for cmd in _dedupe(commands):
        raw_ok, raw_out = exec_fn(path, cmd)
        outcome, detail = classify_bedrock_result(cmd, raw_ok, raw_out)
        if outcome == OUTCOME_RESTART_REQUIRED:
            restart_needed.append({"command": cmd, "error": detail})
        elif outcome != OUTCOME_OK:
            failures.append({"command": cmd, "error": detail})
    return failures, restart_needed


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
    running: Optional[bool],
    failures: List[dict],
    restart_only: bool = False,
    restart_reason: Optional[str] = None,
    is_bedrock: bool = False,
    removed_op_xuids: Optional[Iterable[str]] = None,
    removed_op_names: Optional[Iterable[str]] = None,
    removed_whitelist_names: Optional[Iterable[str]] = None,
    removed_allowlist_names: Optional[Iterable[str]] = None,
    pending_commands: Optional[Iterable[str]] = None,
    status_error: Optional[str] = None,
) -> dict:
    """Create the API/persisted live_sync object describing saved vs live permission state."""
    removed_xuids = sorted({str(x) for x in (removed_op_xuids or ()) if bedrock_users.is_xuid(str(x))})
    removed_ops = _dedupe_names(removed_op_names or ())
    removed_wl = _dedupe_names(removed_whitelist_names or ())
    removed_al = _dedupe_names(removed_allowlist_names or ())

    if running is False:
        return {
            "status": STATUS_SAVED_STOPPED,
            "saved": True,
            "applied_live": False,
            "retry_recommended": False,
            "restart_required": False,
            "restart_only": False,
            "restart_reason": None,
            "summary": "Permissions saved. They will apply the next time the server starts.",
            "failed_commands": [],
            "pending_commands": [],
            "removed_op_xuids": [],
            "removed_op_names": [],
            "removed_whitelist_names": [],
            "removed_allowlist_names": [],
            "updated_at": _now_iso(),
        }

    if running is None:
        detail = (status_error or "").strip() or "Couldn't check whether the server is running."
        effective_failures = list(failures) or [{"command": "docker compose ps", "error": detail}]
        pending_cmds = _dedupe(
            list(pending_commands or ())
            + [f["command"] for f in failures if f.get("command") and f.get("command") != "docker compose ps"]
        )
        summary = (
            f"Permissions were saved, but live sync couldn't check whether the server is running ({detail}). "
            "Retry live sync or restart the server to apply them."
        )
        return {
            "status": STATUS_PENDING_RETRY,
            "saved": True,
            "applied_live": False,
            "retry_recommended": True,
            "restart_required": True,
            "restart_only": bool(restart_only),
            "restart_reason": restart_reason if restart_only else None,
            "summary": summary,
            "failed_commands": effective_failures,
            "pending_commands": pending_cmds,
            "removed_op_xuids": removed_xuids,
            "removed_op_names": removed_ops,
            "removed_whitelist_names": removed_wl,
            "removed_allowlist_names": removed_al,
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
        pending_cmds = _dedupe([f["command"] for f in failures if f.get("command")] + list(pending_commands or ()))
        return {
            "status": STATUS_PENDING_RETRY,
            "saved": True,
            "applied_live": False,
            "retry_recommended": True,
            "restart_required": True,
            "restart_only": bool(restart_only),
            "restart_reason": restart_reason if restart_only else None,
            "summary": summary,
            "failed_commands": failures,
            "pending_commands": pending_cmds,
            "removed_op_xuids": removed_xuids,
            "removed_op_names": removed_ops,
            "removed_whitelist_names": removed_wl,
            "removed_allowlist_names": removed_al,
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
            "restart_reason": summary,
            "summary": summary,
            "failed_commands": [],
            "pending_commands": [],
            "removed_op_xuids": removed_xuids,
            "removed_op_names": removed_ops,
            "removed_whitelist_names": removed_wl,
            "removed_allowlist_names": removed_al,
            "updated_at": _now_iso(),
        }

    return {
        "status": STATUS_APPLIED,
        "saved": True,
        "applied_live": True,
        "retry_recommended": False,
        "restart_required": False,
        "restart_only": False,
        "restart_reason": None,
        "summary": "Permissions saved and applied to the running server.",
        "failed_commands": [],
        "pending_commands": [],
        "removed_op_xuids": [],
        "removed_op_names": [],
        "removed_whitelist_names": [],
        "removed_allowlist_names": [],
        "updated_at": _now_iso(),
    }


def merge_restart_reasons(*reasons: Optional[str]) -> Optional[str]:
    """Combine distinct restart-required reasons into a single clear message."""
    seen = []
    for r in reasons:
        cleaned = (r or "").strip()
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    return " ".join(seen) if seen else None


def meta_value(sync_state: dict) -> Optional[dict]:
    """Return what should be persisted in instance metadata (None when fully synced or stopped)."""
    if sync_state.get("status") in (STATUS_PENDING_RETRY, STATUS_RESTART_REQUIRED):
        return sync_state
    return None
