import os
import re
import shutil
import tempfile

import yaml

from . import server_hardening


def uses_host_docker() -> bool:
    return os.getenv("ISOPOD_DOCKER_MODE") == "host"


def project_name(instance_id: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]", "", instance_id.lower()).lstrip("-_")
    return f"isopod-instance-{slug}" if uses_host_docker() else slug


def project_names(instance_id: str) -> tuple[str, ...]:
    name = project_name(instance_id)
    if uses_host_docker() or name == instance_id:
        return (name,)
    return (name, instance_id)


def command(instance_path: str, *args: str, from_stdin: bool = False) -> list[str]:
    cmd = ["docker", "compose"]
    if uses_host_docker():
        cmd += ["--project-name", project_name(os.path.basename(instance_path))]
    if from_stdin:
        # Launch the exact configuration checked by Start, with paths relative to cwd.
        return cmd + ["--env-file", os.devnull, "-f", "-"] + list(args)
    # Named, so Compose never picks up a compose.yaml or override file left in the folder (#259)
    return cmd + ["-f", "docker-compose.yml"] + list(args)


CF_API_KEY_REF = "${CF_API_KEY}"


def _environment(raw, encode):
    if isinstance(raw, list):
        entries = [item.partition("=") if isinstance(item, str) else (item, "", None) for item in raw]
        values = {k: v for k, sep, v in entries if sep}
    elif isinstance(raw, dict):
        values = raw
    else:
        return raw

    curseforge = str(values.get("TYPE", "")).upper() == "AUTO_CURSEFORGE" or values.get("CURSEFORGE_FILES")

    def convert(key, value):
        if not isinstance(value, str):
            return value
        if encode and curseforge and key == "CF_API_KEY" and value == CF_API_KEY_REF:
            return value
        return value.replace("$", "$$") if encode else value.replace("$$", "$")

    if isinstance(raw, list):
        return [f"{k}={convert(k, v)}" if sep else k for k, sep, v in entries]
    return {k: convert(k, v) for k, v in values.items()}


def environment_values(config, *, encode):
    """Convert between Compose escaping on disk and literal settings in memory."""
    if not isinstance(config, dict) or not isinstance(config.get("services"), dict):
        return config
    services = config["services"].copy()
    for name, service in services.items():
        if isinstance(service, dict) and "environment" in service:
            services[name] = {**service, "environment": _environment(service["environment"], encode)}
    return {**config, "services": services}


def read_yaml(stream):
    return environment_values(yaml.safe_load(stream), encode=False)


def write_yaml(path: str, data, sort_keys: bool = True) -> None:
    """Replace a compose file in one step, so a reader never sees it half-written.

    Writing in place truncates the file first. A request that read it meanwhile got only
    the first part, and saving that back dropped everything after the cut, including the
    image key that sorts after a modpack's long environment (#255).

    Every server's compose file is written through here, so each write also applies the
    container hardening (#237).
    """
    server_hardening.apply_to_compose(data)
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".docker-compose.", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w") as f:
            yaml.dump(environment_values(data, encode=True), f, default_flow_style=False, sort_keys=sort_keys)
            f.flush()
            os.fsync(f.fileno())
        # A new file keeps mkstemp's owner-only mode: it holds the RCON password, and only
        # the backend (root) runs Compose on it. A replaced file keeps the mode it had.
        if os.path.exists(path):
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
