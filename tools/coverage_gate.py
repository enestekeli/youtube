"""
Coverage quality gate and trend tracker.
"""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET


def load_line_rate(coverage_xml: Path) -> float:
    tree = ET.parse(coverage_xml)
    root = tree.getroot()
    line_rate = root.attrib.get("line-rate")
    if line_rate is None:
        raise ValueError("coverage.xml missing 'line-rate' attribute")
    return float(line_rate) * 100.0


def load_history(history_path: Path) -> list[dict[str, Any]]:
    if not history_path.exists():
        return []
    try:
        data = json.loads(history_path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
    except Exception:
        pass
    return []


def save_history(history_path: Path, history: list[dict[str, Any]]) -> None:
    history_path.parent.mkdir(parents=True, exist_ok=True)
    history_path.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8", newline="")


def parse_iso_date(raw: str) -> date:
    return datetime.fromisoformat(raw).date()


def resolve_policy(policy_file: Path, as_of: date) -> tuple[float, dict[str, Any], dict[str, Any] | None]:
    payload = json.loads(policy_file.read_text(encoding="utf-8"))
    phases = payload.get("phases") or []
    normalized = []
    for phase in phases:
        if not isinstance(phase, dict):
            continue
        if "effective_from" not in phase or "min_percent" not in phase:
            continue
        normalized.append(
            {
                "name": str(phase.get("name", "unnamed")),
                "effective_from": str(phase["effective_from"]),
                "min_percent": float(phase["min_percent"]),
            }
        )
    if not normalized:
        raise ValueError(f"Coverage policy has no valid phases: {policy_file}")

    normalized.sort(key=lambda p: parse_iso_date(p["effective_from"]))
    active = normalized[0]
    for phase in normalized:
        if parse_iso_date(phase["effective_from"]) <= as_of:
            active = phase

    next_phase = None
    for phase in normalized:
        if parse_iso_date(phase["effective_from"]) > as_of:
            next_phase = phase
            break

    return float(active["min_percent"]), active, next_phase


def main() -> int:
    parser = argparse.ArgumentParser(description="Enforce coverage threshold and write trend history.")
    parser.add_argument("--coverage-xml", default="coverage.xml")
    parser.add_argument("--min-percent", type=float)
    parser.add_argument("--policy-file", default="")
    parser.add_argument("--as-of-date", default="")
    parser.add_argument("--history-file", default="artifacts/coverage_history.json")
    parser.add_argument("--summary-file", default="artifacts/coverage_summary.json")
    parser.add_argument("--commit", default="")
    parser.add_argument("--branch", default="")
    parser.add_argument("--run-id", default="")
    args = parser.parse_args()

    coverage_xml = Path(args.coverage_xml)
    history_file = Path(args.history_file)
    summary_file = Path(args.summary_file)
    policy_file = Path(args.policy_file) if args.policy_file else None

    line_percent = round(load_line_rate(coverage_xml), 2)

    if args.as_of_date:
        as_of = parse_iso_date(args.as_of_date)
    else:
        as_of = datetime.now(timezone.utc).date()

    active_phase = None
    next_phase = None
    if args.min_percent is not None:
        min_percent = float(args.min_percent)
    elif policy_file and policy_file.exists():
        min_percent, active_phase, next_phase = resolve_policy(policy_file, as_of)
    else:
        raise ValueError("Provide either --min-percent or a valid --policy-file")

    passed = line_percent >= min_percent

    history = load_history(history_file)
    entry = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "branch": args.branch,
        "commit": args.commit,
        "run_id": args.run_id,
        "line_coverage_percent": line_percent,
        "min_required_percent": min_percent,
        "passed": passed,
        "active_phase": active_phase,
        "next_phase": next_phase,
    }
    history.append(entry)
    history = history[-50:]
    save_history(history_file, history)

    delta = None
    if len(history) >= 2:
        delta = round(history[-1]["line_coverage_percent"] - history[-2]["line_coverage_percent"], 2)

    summary = {
        "current": entry,
        "history_size": len(history),
        "delta_vs_previous": delta,
    }
    summary_file.parent.mkdir(parents=True, exist_ok=True)
    summary_file.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8", newline="")

    trend_text = f"{delta:+.2f}%" if delta is not None else "N/A"
    print(
        "Coverage gate => "
        f"current={line_percent:.2f}% min={min_percent:.2f}% "
        f"trend={trend_text} result={'PASS' if passed else 'FAIL'}"
    )
    if active_phase:
        print(
            f"Active phase: {active_phase['name']} "
            f"(effective_from={active_phase['effective_from']}, min={active_phase['min_percent']:.2f}%)"
        )
    if next_phase:
        print(
            f"Next phase: {next_phase['name']} "
            f"(effective_from={next_phase['effective_from']}, min={next_phase['min_percent']:.2f}%)"
        )
    return 0 if passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
