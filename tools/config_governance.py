"""
Generate config governance outputs:
- Coverage report for Settings vs .env.example vs settings_ui.py
- Config catalog markdown derived from Settings model fields
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from config.settings import Settings  # noqa: E402


UI_KEY_PATTERN = re.compile(
    r"(?:get_setting|get_bool_setting|get_int_setting|get_float_setting|save_setting)\(\s*['\"]([A-Z0-9_]+)['\"]"
)


@dataclass
class FieldRow:
    env_key: str
    field_name: str
    default_value: str
    in_env_example: bool
    in_ui: bool


def _normalize_default(value: Any) -> str:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (list, dict, tuple, set)):
        text = json.dumps(value, ensure_ascii=False, default=str)
    else:
        text = str(value)
    text = text.replace("\n", "\\n")
    if len(text) > 120:
        return text[:117] + "..."
    return text


def load_env_keys(env_file: Path) -> set[str]:
    keys: set[str] = set()
    for raw in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        keys.add(line.split("=", 1)[0].strip())
    return keys


def load_ui_keys(ui_file: Path) -> set[str]:
    text = ui_file.read_text(encoding="utf-8", errors="ignore")
    return {m.group(1) for m in UI_KEY_PATTERN.finditer(text)}


def build_rows(settings_cls: type[Settings], env_keys: set[str], ui_keys: set[str]) -> list[FieldRow]:
    rows: list[FieldRow] = []
    for field_name in sorted(settings_cls.model_fields.keys()):
        field = settings_cls.model_fields[field_name]
        env_key = field_name.upper()
        default = _normalize_default(field.default)
        rows.append(
            FieldRow(
                env_key=env_key,
                field_name=field_name,
                default_value=default,
                in_env_example=env_key in env_keys,
                in_ui=env_key in ui_keys,
            )
        )
    return rows


def build_report(rows: list[FieldRow], env_keys: set[str], ui_keys: set[str]) -> dict[str, Any]:
    total = len(rows)
    env_covered = sum(1 for r in rows if r.in_env_example)
    ui_covered = sum(1 for r in rows if r.in_ui)

    model_env_keys = {r.env_key for r in rows}

    missing_in_env = sorted(r.env_key for r in rows if not r.in_env_example)
    missing_in_ui = sorted(r.env_key for r in rows if not r.in_ui)
    extra_env = sorted(env_keys - model_env_keys)
    extra_ui = sorted(ui_keys - model_env_keys)

    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "totals": {
            "settings_fields": total,
            "env_keys": len(env_keys),
            "ui_keys": len(ui_keys),
            "env_covered": env_covered,
            "ui_covered": ui_covered,
            "env_coverage_percent": round((env_covered / total) * 100, 2) if total else 0.0,
            "ui_coverage_percent": round((ui_covered / total) * 100, 2) if total else 0.0,
        },
        "missing_in_env": missing_in_env,
        "missing_in_ui": missing_in_ui,
        "extra_env": extra_env,
        "extra_ui": extra_ui,
    }


def build_catalog_markdown(rows: list[FieldRow], report: dict[str, Any]) -> str:
    totals = report["totals"]
    lines = [
        "# Config Catalog (TR)",
        "",
        "Bu dosya otomatik uretilir: `python tools/config_governance.py`",
        "",
        f"- Settings alan sayisi: `{totals['settings_fields']}`",
        f"- `.env.example` coverage: `{totals['env_covered']}/{totals['settings_fields']}` (`{totals['env_coverage_percent']}%`)",
        f"- UI coverage: `{totals['ui_covered']}/{totals['settings_fields']}` (`{totals['ui_coverage_percent']}%`)",
        "",
        "## Alanlar",
        "",
        "| ENV Key | Field | Default | .env.example | UI |",
        "|---|---|---|---|---|",
    ]

    for row in rows:
        in_env = "Yes" if row.in_env_example else "No"
        in_ui = "Yes" if row.in_ui else "No"
        default = row.default_value.replace("|", "\\|")
        lines.append(f"| `{row.env_key}` | `{row.field_name}` | `{default}` | {in_env} | {in_ui} |")

    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate config governance report and config catalog.")
    parser.add_argument("--env-file", default=".env.example")
    parser.add_argument("--ui-file", default="settings_ui.py")
    parser.add_argument("--catalog-out", default="docs/CONFIG_CATALOG_TR.md")
    parser.add_argument("--report-out", default="artifacts/config_governance_report.json")
    args = parser.parse_args()

    env_file = Path(args.env_file)
    ui_file = Path(args.ui_file)
    catalog_out = Path(args.catalog_out)
    report_out = Path(args.report_out)

    env_keys = load_env_keys(env_file)
    ui_keys = load_ui_keys(ui_file)
    rows = build_rows(Settings, env_keys, ui_keys)
    report = build_report(rows, env_keys, ui_keys)
    catalog_md = build_catalog_markdown(rows, report)

    catalog_out.parent.mkdir(parents=True, exist_ok=True)
    report_out.parent.mkdir(parents=True, exist_ok=True)

    catalog_out.write_text(catalog_md, encoding="utf-8", newline="")
    report_out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8", newline="")

    print(f"Config catalog written: {catalog_out}")
    print(f"Config report written: {report_out}")
    print(
        "Coverage => "
        f"env: {report['totals']['env_covered']}/{report['totals']['settings_fields']} "
        f"({report['totals']['env_coverage_percent']}%), "
        f"ui: {report['totals']['ui_covered']}/{report['totals']['settings_fields']} "
        f"({report['totals']['ui_coverage_percent']}%)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
