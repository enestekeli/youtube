"""
Release deployment helper supporting rolling and blue/green strategies over SSH.
"""

from __future__ import annotations

import argparse
import shlex
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.request import Request, urlopen


@dataclass
class DeployConfig:
    strategy: str
    host: str
    user: str
    ssh_key: Path
    project_dir: str
    compose_file: str
    service: str
    image_tag: str
    health_url: str
    health_timeout_sec: int
    health_interval_sec: int
    switch_command_template: str
    blue_slot_file: str
    dry_run: bool


def run_local(cmd: list[str], dry_run: bool) -> None:
    print(f"$ {' '.join(shlex.quote(part) for part in cmd)}")
    if dry_run:
        return
    subprocess.run(cmd, check=True)


def run_remote(cfg: DeployConfig, remote_script: str) -> None:
    ssh_cmd = [
        "ssh",
        "-i",
        str(cfg.ssh_key),
        "-o",
        "StrictHostKeyChecking=accept-new",
        f"{cfg.user}@{cfg.host}",
        remote_script,
    ]
    run_local(ssh_cmd, cfg.dry_run)


def check_health(url: str, timeout_sec: int, interval_sec: int, dry_run: bool) -> None:
    if dry_run:
        print(f"[dry-run] healthcheck skipped: {url}")
        return

    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            req = Request(url, method="GET")
            with urlopen(req, timeout=5) as resp:
                status = getattr(resp, "status", 200)
                if 200 <= int(status) < 400:
                    print(f"Healthcheck passed: {url} ({status})")
                    return
        except Exception:
            pass
        time.sleep(interval_sec)
    raise RuntimeError(f"Healthcheck failed within timeout: {url}")


def rolling_deploy(cfg: DeployConfig) -> None:
    remote = (
        f"set -euo pipefail; "
        f"cd {shlex.quote(cfg.project_dir)}; "
        f"export IMAGE_TAG={shlex.quote(cfg.image_tag)}; "
        f"docker compose -f {shlex.quote(cfg.compose_file)} pull {shlex.quote(cfg.service)}; "
        f"docker compose -f {shlex.quote(cfg.compose_file)} up -d --no-deps --force-recreate {shlex.quote(cfg.service)}"
    )
    run_remote(cfg, remote)
    check_health(cfg.health_url, cfg.health_timeout_sec, cfg.health_interval_sec, cfg.dry_run)


def blue_green_deploy(cfg: DeployConfig) -> None:
    get_active = (
        f"set -euo pipefail; "
        f"cd {shlex.quote(cfg.project_dir)}; "
        f"if [ -f {shlex.quote(cfg.blue_slot_file)} ]; then cat {shlex.quote(cfg.blue_slot_file)}; else echo blue; fi"
    )
    ssh_cmd = [
        "ssh",
        "-i",
        str(cfg.ssh_key),
        "-o",
        "StrictHostKeyChecking=accept-new",
        f"{cfg.user}@{cfg.host}",
        get_active,
    ]
    active = "blue"
    if cfg.dry_run:
        print(f"$ {' '.join(shlex.quote(part) for part in ssh_cmd)}")
        print("[dry-run] assuming active slot=blue")
    else:
        active = subprocess.check_output(ssh_cmd, text=True).strip().lower() or "blue"
    target = "green" if active == "blue" else "blue"

    deploy_target = (
        f"set -euo pipefail; "
        f"cd {shlex.quote(cfg.project_dir)}; "
        f"export IMAGE_TAG={shlex.quote(cfg.image_tag)}; "
        f"export DEPLOY_SLOT={shlex.quote(target)}; "
        f"docker compose -f {shlex.quote(cfg.compose_file)} --profile {shlex.quote(target)} pull {shlex.quote(cfg.service)}; "
        f"docker compose -f {shlex.quote(cfg.compose_file)} --profile {shlex.quote(target)} up -d --no-deps --force-recreate {shlex.quote(cfg.service)}"
    )
    run_remote(cfg, deploy_target)
    check_health(cfg.health_url, cfg.health_timeout_sec, cfg.health_interval_sec, cfg.dry_run)

    switch_cmd = cfg.switch_command_template.format(slot=target, previous=active)
    switch_remote = (
        f"set -euo pipefail; "
        f"cd {shlex.quote(cfg.project_dir)}; "
        f"{switch_cmd}; "
        f"echo {shlex.quote(target)} > {shlex.quote(cfg.blue_slot_file)}"
    )
    run_remote(cfg, switch_remote)


def main() -> int:
    parser = argparse.ArgumentParser(description="Deploy release with rolling or blue/green strategy.")
    parser.add_argument("--strategy", choices=["rolling", "blue-green"], required=True)
    parser.add_argument("--host", required=True)
    parser.add_argument("--user", required=True)
    parser.add_argument("--ssh-key", required=True)
    parser.add_argument("--project-dir", required=True)
    parser.add_argument("--compose-file", default="docker-compose.yml")
    parser.add_argument("--service", default="app")
    parser.add_argument("--image-tag", required=True)
    parser.add_argument("--health-url", required=True)
    parser.add_argument("--health-timeout-sec", type=int, default=120)
    parser.add_argument("--health-interval-sec", type=int, default=5)
    parser.add_argument(
        "--switch-command-template",
        default="echo switching-to-{slot}",
        help="Only for blue-green. Example: 'sudo /usr/local/bin/switch_upstream {slot}'",
    )
    parser.add_argument("--blue-slot-file", default=".active_slot")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    cfg = DeployConfig(
        strategy=args.strategy,
        host=args.host,
        user=args.user,
        ssh_key=Path(args.ssh_key),
        project_dir=args.project_dir,
        compose_file=args.compose_file,
        service=args.service,
        image_tag=args.image_tag,
        health_url=args.health_url,
        health_timeout_sec=args.health_timeout_sec,
        health_interval_sec=args.health_interval_sec,
        switch_command_template=args.switch_command_template,
        blue_slot_file=args.blue_slot_file,
        dry_run=bool(args.dry_run),
    )

    if cfg.strategy == "rolling":
        rolling_deploy(cfg)
    else:
        blue_green_deploy(cfg)

    print(f"Deployment completed with strategy={cfg.strategy}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
