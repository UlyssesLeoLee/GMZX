#!/usr/bin/env python3
"""One-shot WeChat CloudRun deployment for the ECHO FRONT Rust gateway.

Wraps the official @wxcloud/cli (wxcloud) so that the console steps become a
single local command:

    wxcloud login -a <appid> -k <key>                     (only if needed)
    wxcloud env:list --json                                discover env id
    wxcloud service:create -e <env> -s echo-front --json   create service
    wxcloud run:deploy ... --releaseType FULL --noConfirm  build + 100% traffic
    -> write <env> into minigame/utils/cloud_config.js

Credentials come from --app-id/--private-key or the WXCLOUD_APPID /
WXCLOUD_PRIVATE_KEY environment variables. They are never written to disk and
never printed (redacted in command echoes). No deploy is attempted without a
logged-in CLI: --check is offline-only and --dry-run prints the plan.

Official CLI docs:
https://developers.weixin.qq.com/miniprogram/dev/wxcloudrun/src/guide/cli/
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "server"
CONFIG = ROOT / "minigame" / "utils" / "cloud_config.js"
SERVICE = "echo-front"
CONTAINER_PORT = 3000
REGION = "ap-shanghai"
REMARK = "ECHO FRONT Rust authoritative gateway"
ENV_PARAMS = "ECHO_HOST=0.0.0.0&ECHO_PORT=3000"


def log(message: str) -> None:
    print("[cloudrun] " + message, flush=True)


def die(message: str, code: int = 1) -> "NoReturn":  # type: ignore[name-defined]
    print("[cloudrun] ERROR: " + message, file=sys.stderr, flush=True)
    raise SystemExit(code)


def cli_base() -> list[str]:
    """Resolve a wxcloud invocation that works under both cmd.exe and Git Bash."""
    node = shutil.which("node")
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if node and npm:
        try:
            npm_root = subprocess.check_output(
                [npm, "root", "-g"], text=True, timeout=60
            ).strip().splitlines()[-1]
            entry = Path(npm_root) / "@wxcloud" / "cli" / "bin" / "run"
            if entry.is_file():
                return [node, str(entry)]
        except (subprocess.SubprocessError, OSError):
            pass
    for name in ("wxcloud.cmd", "wxcloud"):
        found = shutil.which(name)
        if found:
            return [found]
    return []


def redact(args: list[str]) -> str:
    out = []
    hide_next = False
    for arg in args:
        if hide_next:
            out.append("<redacted>")
            hide_next = False
            continue
        if arg in ("-k", "--privateKey") or arg.startswith("--privateKey="):
            out.append("--privateKey=<redacted>" if "=" in arg else arg)
            hide_next = "=" not in arg
            continue
        out.append(arg)
    return " ".join(out)


def run_cli(base: list[str], args: list[str], *, cwd: Path | None = None,
            capture: bool = False, timeout: int = 3600) -> tuple[int, str]:
    cmd = base + args
    log("$ " + redact(cmd))
    try:
        proc = subprocess.run(
            cmd, cwd=str(cwd) if cwd else None,
            capture_output=capture, text=capture, timeout=timeout, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)
    text = ""
    if capture:
        text = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, text


def parse_json(raw: str) -> dict | None:
    """wxcloud prints a banner before the JSON body; decode the first object."""
    idx = raw.find("{")
    if idx < 0:
        return None
    try:
        value, _ = json.JSONDecoder().raw_decode(raw[idx:])
        return value if isinstance(value, dict) else None
    except (ValueError, json.JSONDecodeError):
        return None


def check_assets() -> None:
    problems = []
    for path in (SERVER / "Dockerfile", SERVER / "container.config.json",
                 SERVER / "Cargo.toml", SERVER / "Cargo.lock",
                 SERVER / "src" / "bin" / "server.rs", CONFIG):
        if not path.is_file():
            problems.append("missing " + str(path.relative_to(ROOT)))
    try:
        cfg = json.loads((SERVER / "container.config.json").read_text(encoding="utf-8"))
        if cfg.get("containerPort") != CONTAINER_PORT:
            problems.append("containerPort != %d" % CONTAINER_PORT)
        if cfg.get("envParams", {}).get("ECHO_HOST") != "0.0.0.0":
            problems.append("envParams ECHO_HOST must be 0.0.0.0")
    except (OSError, ValueError) as exc:
        problems.append("container.config.json unreadable: %s" % exc)
    dockerfile = (SERVER / "Dockerfile").read_text(encoding="utf-8")
    if "EXPOSE %d" % CONTAINER_PORT not in dockerfile:
        problems.append("Dockerfile EXPOSE mismatch")
    if "cargo build --release --locked" not in dockerfile:
        problems.append("Dockerfile must build with --locked")
    config = CONFIG.read_text(encoding="utf-8")
    if not re.search(r"env: '[^']*'", config):
        problems.append("cloud_config.js has no writable env field")
    if SERVICE not in config or "'/ws'" not in config:
        problems.append("cloud_config.js service/path mismatch")
    if problems:
        die("precheck failed:\n  - " + "\n  - ".join(problems))
    log("precheck OK: Dockerfile, container.config.json, Cargo.lock, cloud_config.js")


def login_if_needed(base: list[str], args: argparse.Namespace,
                    dry: bool) -> None:
    app_id = args.app_id or os.environ.get("WXCLOUD_APPID", "")
    key = args.private_key or os.environ.get("WXCLOUD_PRIVATE_KEY", "")
    if app_id and key:
        if dry:
            log("DRY-RUN: would login with appId=%s and a redacted CLI key" % app_id)
            return
        code, out = run_cli(base, ["login", "-a", app_id, "-k", key], capture=True)
        if code != 0 or "失败" in out or "Error:" in out:
            die("wxcloud login failed:\n" + out[-1500:])
        log("CLI login completed")
    else:
        log("no credentials supplied; assuming wxcloud is already logged in")


def discover_env(base: list[str], wanted: str, dry: bool) -> str:
    if wanted:
        log("using explicit envId=%s" % wanted)
        return wanted
    if dry:
        log("DRY-RUN: would call wxcloud env:list --json and auto-select a single env")
        return "<env-from-env:list>"
    code, out = run_cli(base, ["env:list", "--json"], capture=True)
    data = parse_json(out)
    if code != 0 or not data or data.get("code") not in (0, "0"):
        die("wxcloud env:list failed. Log in first with:\n"
            "  wxcloud login -a <AppID> -k <CLI密钥>\n"
            "CLI key: 云托管控制台 → 设置 → CLI 密钥（管理员扫码生成）\n"
            "raw output:\n" + out[-1500:])
    envs = [row.get("EnvId") for row in (data.get("data") or []) if row.get("EnvId")]
    if not envs:
        die("no cloudrun environment found; create one in the console first")
    if len(envs) > 1:
        die("multiple environments found (%s); pass --env <envId>" % ", ".join(envs))
    log("discovered envId=%s" % envs[0])
    return envs[0]


def ensure_service(base: list[str], env: str, dry: bool) -> None:
    if dry:
        log("DRY-RUN: would check service:list then create %s if absent" % SERVICE)
        return
    code, out = run_cli(
        base, ["service:list", "-e", env, "-s", SERVICE, "--json"], capture=True
    )
    existing = False
    data = parse_json(out)
    if data and data.get("code") in (0, "0"):
        rows = data.get("data") or []
        existing = any(r.get("ServerName") == SERVICE for r in rows if isinstance(r, dict))
    if existing:
        log("service %s already exists" % SERVICE)
        return
    if dry:
        log("DRY-RUN: would create service %s (public access OFF)" % SERVICE)
        return
    code, out = run_cli(
        base, ["service:create", "-e", env, "-s", SERVICE, "--json"], capture=True
    )
    created = parse_json(out)
    if code == 0 and (not created or created.get("code") in (0, "0", "ResourceInUse")):
        log("service %s ready (public access OFF)" % SERVICE)
        return
    if created and created.get("code") == "ResourceInUse":
        log("service %s already exists" % SERVICE)
        return
    die("wxcloud service:create failed:\n" + out[-1500:])


def deploy_version(base: list[str], env: str, dry: bool, detach: bool) -> None:
    args = [
        "run:deploy",
        "--targetDir=.",
        "--dockerfile=Dockerfile",
        "--containerPort=%d" % CONTAINER_PORT,
        "--envId=" + env,
        "--serviceName=" + SERVICE,
        "--region=" + REGION,
        "--releaseType=FULL",
        "--noConfirm",
        "--envParams=" + ENV_PARAMS,
        "--remark=" + REMARK,
    ]
    if detach:
        args.append("--detach")
    if dry:
        log("DRY-RUN: would run from %s:" % SERVER)
        log("  " + redact(base + args))
        return
    code, _ = run_cli(base, args, cwd=SERVER)
    if code != 0:
        die("wxcloud run:deploy failed (exit %d); no env was written back" % code)
    log("version deployed with FULL release (100% traffic)")


def write_env(env: str, dry: bool) -> None:
    if env.startswith("<"):
        log("DRY-RUN: would write env into minigame/utils/cloud_config.js")
        return
    text = CONFIG.read_text(encoding="utf-8")
    updated, count = re.subn(r"env: '[^']*'", "env: '%s'" % env, text, count=1)
    if count != 1:
        die("cannot update env in cloud_config.js")
    if dry:
        log("DRY-RUN: would set cloud_config.js env='%s'" % env)
        return
    CONFIG.write_text(updated, encoding="utf-8")
    log("cloud_config.js env='%s' — lobby needs no manual entry" % env)


def make_upload_zip() -> Path:
    """Build the exact code package for the console's 本地上传 option."""
    dest = ROOT / "dist" / "echo-front-server.zip"
    dest.parent.mkdir(parents=True, exist_ok=True)
    names = ["Dockerfile", "container.config.json", "Cargo.toml",
             "Cargo.lock", ".dockerignore"]
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in names:
            path = SERVER / name
            if path.is_file():
                zf.write(path, name)
        for path in sorted((SERVER / "src").rglob("*.rs")):
            zf.write(path, str(path.relative_to(SERVER)))
    log("console upload package: %s (%d bytes)" % (dest.relative_to(ROOT), dest.stat().st_size))
    return dest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="offline asset precheck only")
    parser.add_argument("--dry-run", action="store_true", help="print plan, deploy nothing")
    parser.add_argument("--env", default="", help="cloudrun envId (auto-discovered if omitted)")
    parser.add_argument("--app-id", default="", help="WeChat AppID (or WXCLOUD_APPID)")
    parser.add_argument("--private-key", default="", help="CLI key (or WXCLOUD_PRIVATE_KEY)")
    parser.add_argument("--detach", action="store_true", help="do not stream deploy logs")
    parser.add_argument("--no-write-env", action="store_true",
                        help="do not write env back into cloud_config.js")
    parser.add_argument("--zip", action="store_true",
                        help="build dist/echo-front-server.zip for console upload")
    args = parser.parse_args()

    check_assets()
    if args.zip:
        make_upload_zip()
        return
    base = cli_base()
    if not base:
        if args.check:
            log("wxcloud CLI not installed (offline precheck still passed); "
                "install with: npm install -g @wxcloud/cli")
            return
        die("wxcloud CLI not installed; run: npm install -g @wxcloud/cli")
    log("wxcloud CLI: " + " ".join(base))
    if args.check:
        code, out = run_cli(base, ["--version"], capture=True)
        log("CLI version: " + (out.strip().splitlines()[-1] if out.strip() else "unknown"))
        return

    dry = args.dry_run
    login_if_needed(base, args, dry)
    env = discover_env(base, args.env, dry)
    ensure_service(base, env, dry)
    deploy_version(base, env, dry, args.detach)
    if not args.no_write_env:
        write_env(env, dry)
    if dry:
        log("DRY-RUN complete; nothing was deployed")
    else:
        log("done. Open the lobby and enter battle (transport defaults to cloudrun).")


if __name__ == "__main__":
    main()
