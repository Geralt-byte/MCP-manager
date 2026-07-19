import json
import re
import shlex
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import paramiko
from mcp.server.fastmcp import FastMCP

CONFIG_PATH = Path(__file__).with_name("servers.json")
LOG_DIR = Path(__file__).with_name("logs")
MAX_LOG_TEXT = 4000

mcp = FastMCP("ssh-remote-config")
SESSIONS = {}
SESSION_LOGS = {}

DANGEROUS_PATTERNS = [
    (r"\brm\s+-[^\n;]*r[^\n;]*f\b", "refuses recursive forced removal"),
    (r"\bmkfs(?:\.[\w-]+)?\b", "refuses filesystem formatting commands"),
    (r"\bdd\s+.*\bif=", "refuses raw disk copy commands"),
    (r"\bshutdown\b|\breboot\b|\bpoweroff\b|\bhalt\b", "refuses power control commands"),
    (r":\s*\(\s*\)\s*\{", "refuses fork-bomb like shell functions"),
    (r"\bchmod\s+-R\s+777\b", "refuses recursive chmod 777"),
    (r"\bchown\s+-R\b", "refuses recursive ownership changes"),
    (r"\b(curl|wget)\b.*\|\s*(sh|bash)\b", "refuses downloaded script execution"),
    (r">\s*/dev/sd[a-z]\b", "refuses writing directly to block devices"),
]


@dataclass
class Session:
    session_id: str
    session_name: str
    alias: str
    server: dict
    client: object
    log_file: Path
    cwd: str = "~"
    env: dict = field(default_factory=dict)
    created_at: str = field(default_factory=lambda: now())
    last_used_at: str = field(default_factory=lambda: now())


def now():
    return datetime.now(timezone.utc).isoformat()


def load_config(path=CONFIG_PATH):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {"global_agent_rules": [], "servers": data}
    return data


def find_server(alias, path=CONFIG_PATH):
    config = load_config(path)
    global_rules = config.get("global_agent_rules", [])
    for server in config.get("servers", []):
        if server.get("alias") == alias:
            merged = dict(server)
            merged["effective_agent_rules"] = global_rules + server.get("agent_rules", [])
            return merged
    return None


def list_ssh_remotes_from_file(path=CONFIG_PATH):
    config = load_config(path)
    remotes = []
    for server in config.get("servers", []):
        remotes.append({
            "alias": server.get("alias"),
            "ssh_host": server.get("ssh_host"),
            "ssh_user": server.get("ssh_user"),
            "ssh_port": server.get("ssh_port", 22),
            "has_root": bool(server.get("has_root")),
            "agent_rules": config.get("global_agent_rules", []) + server.get("agent_rules", []),
        })
    return dumps({"remotes": remotes})


def get_ssh_remote_config_from_file(alias, path=CONFIG_PATH):
    server = find_server(alias, path)
    return dumps({"found": server is not None, "server": server})


def dumps(value):
    return json.dumps(value, ensure_ascii=False)


def truncate(text, limit=MAX_LOG_TEXT):
    text = text or ""
    return text if len(text) <= limit else text[:limit] + "...[truncated]"


def check_command_safety(command, server, safety_override=False, approval_note=None):
    for pattern, reason in DANGEROUS_PATTERNS:
        if re.search(pattern, command, re.IGNORECASE):
            return safety_result(reason, safety_override, approval_note)

    stripped = command.strip()
    if stripped.startswith("sudo "):
        allowlist = server.get("sudo_allowlist", [])
        if not any(stripped.startswith(prefix) for prefix in allowlist):
            return safety_result("sudo command is not in sudo_allowlist", safety_override, approval_note)

    return {"allowed": True, "blocked": False, "override": False, "reason": None, "can_override": False}


def safety_result(reason, safety_override=False, approval_note=None):
    if safety_override and approval_note:
        return {"allowed": True, "blocked": False, "override": True, "reason": reason, "can_override": False}
    if safety_override and not approval_note:
        reason = reason + "; approval_note is required for safety_override"
    return {"allowed": False, "blocked": True, "override": False, "reason": reason, "can_override": True}


def new_client():
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    return client


def open_session(alias, session_name, config_path=CONFIG_PATH, log_dir=LOG_DIR, client_factory=new_client):
    server = find_server(alias, config_path)
    if server is None:
        return dumps({"opened": False, "error": f"unknown alias: {alias}"})

    client = client_factory()
    client.connect(
        hostname=server["ssh_host"],
        port=int(server.get("ssh_port", 22)),
        username=server["ssh_user"],
        key_filename=server["ssh_key"],
        timeout=10,
    )
    Path(log_dir).mkdir(parents=True, exist_ok=True)
    session_id = uuid.uuid4().hex[:12]
    log_file = Path(log_dir) / f"{session_id}.jsonl"
    session = Session(session_id, session_name, alias, server, client, log_file)
    SESSIONS[session_id] = session
    SESSION_LOGS[session_id] = log_file
    write_log(session, {"event": "open_session"})
    return dumps(session_info(session, opened=True))


def close_session(session_id):
    session = SESSIONS.pop(session_id, None)
    if session is None:
        return dumps({"closed": False, "error": "unknown session_id"})
    write_log(session, {"event": "close_session"})
    session.client.close()
    return dumps({"closed": True, "session_id": session_id})


def list_sessions():
    return dumps({"sessions": [session_info(session) for session in SESSIONS.values()]})


def session_info(session, opened=None):
    info = {
        "session_id": session.session_id,
        "session_name": session.session_name,
        "alias": session.alias,
        "ssh_host": session.server.get("ssh_host"),
        "ssh_user": session.server.get("ssh_user"),
        "cwd": session.cwd,
        "env": session.env,
        "created_at": session.created_at,
        "last_used_at": session.last_used_at,
        "log_file": str(session.log_file),
    }
    if opened is not None:
        info["opened"] = opened
    return info


def run_command(session_id, command, cwd=None, timeout_seconds=30, safety_override=False, approval_note=None):
    session = SESSIONS.get(session_id)
    if session is None:
        return dumps({"blocked": True, "error": "unknown session_id"})

    session.last_used_at = now()
    if cwd:
        session.cwd = cwd

    state_change = apply_state_change(session, command)
    if state_change is not None:
        write_log(session, state_change)
        return dumps(state_change)

    safety = check_command_safety(command, session.server, safety_override, approval_note)
    if not safety["allowed"]:
        result = {
            "blocked": True,
            "reason": safety["reason"],
            "can_override": safety["can_override"],
            "message": "请先向用户确认，确认后带 safety_override=true 和 approval_note 再调用。",
        }
        write_log(session, {**result, "command": command, "approval_note": approval_note})
        return dumps(result)

    wrapped = wrap_command(session, command)
    _, stdout, stderr = session.client.exec_command(wrapped, timeout=timeout_seconds)
    stdout_text = stdout.read().decode("utf-8", errors="replace")
    stderr_text = stderr.read().decode("utf-8", errors="replace")
    exit_status = stdout.channel.recv_exit_status()
    result = {
        "blocked": False,
        "override": safety["override"],
        "reason": safety["reason"],
        "session_id": session_id,
        "command": command,
        "executed_command": wrapped,
        "cwd": session.cwd,
        "exit_status": exit_status,
        "stdout": stdout_text,
        "stderr": stderr_text,
    }
    write_log(session, {**result, "approval_note": approval_note})
    return dumps(result)


def apply_state_change(session, command):
    stripped = command.strip()
    if stripped == "cd":
        session.cwd = "~"
        return {"blocked": False, "state_change": "cwd", "cwd": session.cwd, "command": command}
    if stripped.startswith("cd "):
        session.cwd = stripped[3:].strip() or "~"
        return {"blocked": False, "state_change": "cwd", "cwd": session.cwd, "command": command}
    if stripped.startswith("export "):
        assignment = stripped[7:].strip()
        if "=" not in assignment:
            return {"blocked": True, "reason": "export requires NAME=value", "command": command}
        key, value = assignment.split("=", 1)
        session.env[key.strip()] = value.strip().strip("\"'")
        return {"blocked": False, "state_change": "env", "env": session.env, "command": command}
    return None


def wrap_command(session, command):
    env = " ".join(f"{shlex.quote(key)}={shlex.quote(value)}" for key, value in session.env.items())
    prefix = f"cd {quote_cwd(session.cwd)} && "
    if env:
        prefix += env + " "
    return prefix + command


def quote_cwd(cwd):
    return "~" if cwd == "~" else shlex.quote(cwd)


def write_log(session, entry):
    session.log_file.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "time": now(),
        "alias": session.alias,
        "session_id": session.session_id,
        "session_name": session.session_name,
        "cwd": session.cwd,
    }
    record.update(entry)
    if "stdout" in record:
        record["stdout"] = truncate(record["stdout"])
    if "stderr" in record:
        record["stderr"] = truncate(record["stderr"])
    with session.log_file.open("a", encoding="utf-8") as file:
        file.write(dumps(record) + "\n")


def read_session_logs(session_id, limit=50):
    session = SESSIONS.get(session_id)
    log_file = session.log_file if session is not None else SESSION_LOGS.get(session_id)
    if log_file is None:
        return dumps({"found": False, "entries": []})
    if not log_file.exists():
        return dumps({"found": True, "entries": []})
    lines = log_file.read_text(encoding="utf-8").splitlines()[-int(limit):]
    return dumps({"found": True, "entries": [json.loads(line) for line in lines]})


@mcp.tool()
def list_ssh_remotes() -> str:
    """List configured SSH remote aliases with host, user, root status, and effective agent rules."""
    return list_ssh_remotes_from_file()


@mcp.tool()
def get_ssh_remote_config(alias: str) -> str:
    """Return SSH connection config and effective agent rules for a configured remote alias."""
    return get_ssh_remote_config_from_file(alias)


@mcp.tool()
def open_ssh_session(alias: str, session_name: str) -> str:
    """Open a managed SSH session for a configured remote alias and create a per-session log file."""
    return open_session(alias, session_name)


@mcp.tool()
def close_ssh_session(session_id: str) -> str:
    """Close an opened managed SSH session while keeping its session log readable."""
    return close_session(session_id)


@mcp.tool()
def list_ssh_sessions() -> str:
    """List active managed SSH sessions with alias, user, cwd, env, and log file path."""
    return list_sessions()


@mcp.tool()
def run_ssh_command(
    session_id: str,
    command: str,
    cwd: str | None = None,
    timeout_seconds: int = 30,
    safety_override: bool = False,
    approval_note: str | None = None,
) -> str:
    """Run a guarded command over an opened SSH session with safety checks and per-session logging."""
    return run_command(session_id, command, cwd, timeout_seconds, safety_override, approval_note)


@mcp.tool()
def get_ssh_session_logs(session_id: str, limit: int = 50) -> str:
    """Read recent JSONL log entries for a managed SSH session."""
    return read_session_logs(session_id, limit)


if __name__ == "__main__":
    mcp.run()
