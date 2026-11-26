"""Validate or start the local portal's dedicated Nginx; no business imports."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit


PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = PROJECT_ROOT / "deploy/navigation/nginx.conf.template"
DIST = PROJECT_ROOT / "frontend/dist"


def port_number(value: str) -> int:
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("integer port required") from exc
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be 1..65535")
    return port


def config_path(value: Path) -> str:
    """Quote-safe absolute paths for the Nginx template."""
    text = value.resolve().as_posix()
    if any(character in text for character in ('"', '$', '\n', '\r', ';')):
        raise ValueError("Unsupported character in Nginx configuration path")
    return text


def load_profile(name: str) -> dict:
    if name not in ("windows-dev", "ubuntu-dev", "prod"):
        raise ValueError("Unknown portal environment profile")
    return json.loads((PROJECT_ROOT / "deploy/navigation/environments" / f"{name}.json").read_text(encoding="utf-8"))


def public_configuration(profile: dict) -> dict:
    return {"environment": profile["environment"], "label": profile["label"],
            "strategies": {
                key: {"enabled": bool(profile[f"{key}_upstream"]),
                      "reason": "本环境未配置该策略服务；研究能力尚未正式发布"}
                for key in ("funnel", "vpa", "chanvpa")}}


def proxy_directive(upstream: str | None) -> str:
    if upstream is None:
        return 'default_type application/json; return 503 \'{"status":"unavailable","error":"Strategy service is not configured for this environment"}\';'
    parsed = urlsplit(upstream)
    if (parsed.scheme != "http" or not parsed.hostname or not parsed.port
            or parsed.path or parsed.query or parsed.fragment or parsed.username
            or any(char in upstream for char in (';', '"', '$', '\n', '\r', ' ', '{', '}'))):
        raise ValueError("Explicit HTTP upstream origin with port required")
    return f"proxy_pass {upstream};"


def render_config(dist: Path, mime_types: Path, port: int, *, checking: bool = False,
                  profile: dict | None = None, public_file: Path | None = None) -> str:
    if not 1 <= port <= 65535:
        raise ValueError("port must be 1..65535")
    if not (dist / "index.html").is_file():
        raise FileNotFoundError("Build frontend/dist/index.html before starting Nginx")
    if not mime_types.is_file():
        raise FileNotFoundError(f"Nginx mime.types missing: {mime_types}")
    profile = profile or load_profile("windows-dev")
    public_file = public_file or dist / "portal-config.json"
    return (TEMPLATE.read_text(encoding="utf-8")
            .replace("__DIST_ROOT__", config_path(dist))
            .replace("__MIME_TYPES__", config_path(mime_types))
            .replace("__PID_FILE__", "logs/nginx-check.pid" if checking else "logs/nginx.pid")
            .replace("__PUBLIC_CONFIG__", config_path(public_file))
            .replace("__FUNNEL_PROXY__", proxy_directive(profile["funnel_upstream"]))
            .replace("__BACKEND_PROXY__", proxy_directive(profile["backend_upstream"]))
            .replace("__PORT__", str(port)))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nginx", type=Path, required=True, help="Explicit portable Nginx executable")
    parser.add_argument("--port", type=port_number, default=19090)
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--profile", choices=("windows-dev", "ubuntu-dev", "prod"),
                        default="windows-dev" if os.name == "nt" else "ubuntu-dev")
    parser.add_argument("--mime-types", type=Path, help="Linux system mime.types if outside the Nginx executable directory")
    parser.add_argument("--check", action="store_true", help="Write dedicated runtime config and run nginx -t only")
    args = parser.parse_args()
    executable = args.nginx.resolve(strict=True)
    runtime = (args.runtime or Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local/share")))
               / "quantaxis-local/navigation-nginx").resolve()
    profile = load_profile(args.profile)
    public_file = runtime / "conf/portal-config.json"
    mime_types = args.mime_types or executable.parent / "conf/mime.types"
    text = render_config(DIST, mime_types, args.port, checking=args.check,
                         profile=profile, public_file=public_file)
    # Never replace configuration for an instance that may still be running.
    if (runtime / "logs/nginx.pid").exists():
        parser.error("Runtime has an Nginx PID file; inspect the existing instance before reuse")
    (runtime / "conf").mkdir(parents=True, exist_ok=True)
    (runtime / "logs").mkdir(exist_ok=True)
    (runtime / "temp").mkdir(exist_ok=True)
    public_file.write_text(json.dumps(public_configuration(profile), ensure_ascii=False), encoding="utf-8")
    configuration = runtime / "conf" / ("nginx-check.conf" if args.check else "nginx.conf")
    configuration.write_text(text, encoding="utf-8")
    command = [str(executable), "-p", runtime.as_posix() + "/", "-c", configuration.as_posix()]
    subprocess.run(command + ["-t"], check=True, timeout=15, cwd=runtime)
    if args.check:
        return
    if os.name == "nt":
        flags = subprocess.CREATE_NO_WINDOW
    else:
        flags = 0
    with (runtime / "logs/launcher.log").open("ab") as output:
        process = subprocess.Popen(command, cwd=runtime, stdout=output, stderr=output,
                                   creationflags=flags, start_new_session=os.name != "nt")
    print(f"Nginx launch requested; launcher PID={process.pid}; http://127.0.0.1:{args.port}/", flush=True)
    print(f"Verify the listener, HTTP responses and browser; logs: {runtime / 'logs'}", flush=True)


if __name__ == "__main__":
    main()
