"""
Central observability dashboard generator.

Produces:
- dashboards/observability_latest.json
- dashboards/observability_latest.html
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List

from loguru import logger

from config.settings import settings
from utils.metrics import get_metrics_collector
from utils.cost_tracker import get_cost_tracker


class ObservabilityDashboard:
    """Build centralized observability artifacts from metrics/cost/run/analytics data."""

    def __init__(self):
        self.root_dir = settings.root_dir
        self.dashboard_dir = self.root_dir / "dashboards"
        self.dashboard_dir.mkdir(exist_ok=True)
        self.metrics_collector = get_metrics_collector()
        self.cost_tracker = get_cost_tracker()
        self.analytics_db_path = self.root_dir / "analytics.db"
        self.run_registry_db_path = self.root_dir / "automation_registry.db"

    def refresh(self, days: int = None) -> Path:
        """Regenerate dashboard JSON + HTML from the latest data."""
        if days is None:
            days = int(settings.observability_default_days)
        payload = self._build_payload(days=days)
        json_path = self.dashboard_dir / "observability_latest.json"
        html_path = self.dashboard_dir / "observability_latest.html"

        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)

        with open(html_path, "w", encoding="utf-8") as f:
            f.write(self._to_html(payload))

        logger.info(f"Observability dashboard updated: {json_path}")
        return json_path

    def _build_payload(self, days: int) -> Dict[str, Any]:
        now = datetime.now()
        start_dt = now - timedelta(days=days)
        start_iso = start_dt.isoformat()

        pipeline_summary = self._pipeline_summary(days=days)
        ocr_summary = self._ocr_summary(start_iso=start_iso)
        retry_summary = self._retry_summary(start_iso=start_iso)
        cost_summary = self._cost_summary(days=days, start_iso=start_iso)

        return {
            "generated_at": now.isoformat(),
            "window_days": days,
            "pipeline": pipeline_summary,
            "ocr": ocr_summary,
            "retry": retry_summary,
            "cost": cost_summary,
        }

    def _pipeline_summary(self, days: int) -> Dict[str, Any]:
        daily = []
        durations: List[float] = []
        ocr_durations: List[float] = []
        render_durations: List[float] = []
        step_samples: Dict[str, List[float]] = {}

        for i in range(days):
            d = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
            agg = self.metrics_collector.get_daily_metrics(d)
            daily.append(
                {
                    "date": d,
                    "total_runs": agg.total_runs,
                    "success_rate": agg.success_rate,
                    "avg_duration": agg.avg_duration,
                    "avg_retry_count": agg.avg_retry_count,
                }
            )
            if agg.avg_duration > 0:
                durations.append(agg.avg_duration)

            metrics_file = self.root_dir / "metrics" / f"metrics_{d}.jsonl"
            if metrics_file.exists():
                with open(metrics_file, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            record = json.loads(line)
                        except Exception:
                            continue
                        ocr_durations.append(float(record.get("ocr_duration", 0.0) or 0.0))
                        render_durations.append(float(record.get("video_render_duration", 0.0) or 0.0))
                        step_durations = record.get("step_durations") or {}
                        if isinstance(step_durations, dict):
                            for step_name, step_duration in step_durations.items():
                                try:
                                    value = float(step_duration)
                                except Exception:
                                    continue
                                step_samples.setdefault(step_name, []).append(value)

        step_duration_stats: Dict[str, Dict[str, float]] = {}
        for step_name, values in step_samples.items():
            if not values:
                continue
            sorted_vals = sorted(values)
            count = len(sorted_vals)
            p50_idx = max(0, min(count - 1, int(round(0.50 * (count - 1)))))
            p95_idx = max(0, min(count - 1, int(round(0.95 * (count - 1)))))
            step_duration_stats[step_name] = {
                "count": int(count),
                "avg": float(sum(sorted_vals) / count),
                "p50": float(sorted_vals[p50_idx]),
                "p95": float(sorted_vals[p95_idx]),
            }

        return {
            "daily": list(reversed(daily)),
            "avg_duration_window": (sum(durations) / len(durations)) if durations else 0.0,
            "avg_ocr_duration_window": (sum(ocr_durations) / len(ocr_durations)) if ocr_durations else 0.0,
            "avg_render_duration_window": (sum(render_durations) / len(render_durations)) if render_durations else 0.0,
            "step_duration_stats": dict(sorted(step_duration_stats.items())),
        }

    def _ocr_summary(self, start_iso: str) -> Dict[str, Any]:
        if not self.analytics_db_path.exists():
            return {"videos": 0, "final_ocr_verified_rate": 0.0}

        with sqlite3.connect(self.analytics_db_path) as conn:
            total = conn.execute(
                "SELECT COUNT(*) FROM videos WHERE timestamp >= ?",
                (start_iso,),
            ).fetchone()[0]
            verified = conn.execute(
                "SELECT COUNT(*) FROM videos WHERE timestamp >= ? AND final_ocr_verified = 1",
                (start_iso,),
            ).fetchone()[0]

        rate = (verified / total * 100.0) if total else 0.0
        return {
            "videos": int(total),
            "verified_videos": int(verified),
            "final_ocr_verified_rate": rate,
        }

    def _retry_summary(self, start_iso: str) -> Dict[str, Any]:
        if not self.run_registry_db_path.exists():
            return {"total_failed_steps": 0, "reasons": {}, "steps": {}}

        reasons: Dict[str, int] = {}
        steps: Dict[str, int] = {}
        failed_steps = 0

        with sqlite3.connect(self.run_registry_db_path) as conn:
            rows = conn.execute(
                "SELECT step_name, error FROM pipeline_steps WHERE status = 'failed' AND timestamp >= ?",
                (start_iso,),
            ).fetchall()

        for step_name, error_blob in rows:
            failed_steps += 1
            steps[step_name] = steps.get(step_name, 0) + 1

            reason = "Unknown"
            if error_blob:
                try:
                    parsed = json.loads(error_blob)
                    reason = parsed.get("reason") or parsed.get("code") or parsed.get("message") or "Unknown"
                except Exception:
                    reason = str(error_blob)
            reasons[reason] = reasons.get(reason, 0) + 1

        return {
            "total_failed_steps": failed_steps,
            "reasons": dict(sorted(reasons.items(), key=lambda x: x[1], reverse=True)),
            "steps": dict(sorted(steps.items(), key=lambda x: x[1], reverse=True)),
        }

    def _cost_summary(self, days: int, start_iso: str) -> Dict[str, Any]:
        daily = []
        total_cost = 0.0

        for i in range(days):
            d = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
            c = self.cost_tracker.get_daily_cost(d)
            total_cost += c
            daily.append(
                {
                    "date": d,
                    "total_cost_usd": c,
                    "breakdown": self.cost_tracker.get_cost_breakdown(d),
                }
            )

        videos = 0
        if self.analytics_db_path.exists():
            with sqlite3.connect(self.analytics_db_path) as conn:
                videos = conn.execute(
                    "SELECT COUNT(*) FROM videos WHERE timestamp >= ?",
                    (start_iso,),
                ).fetchone()[0]

        return {
            "daily": list(reversed(daily)),
            "total_cost_window_usd": total_cost,
            "videos_window": int(videos),
            "cost_per_video_usd": (total_cost / videos) if videos else 0.0,
        }

    @staticmethod
    def _to_html(payload: Dict[str, Any]) -> str:
        pipeline = payload["pipeline"]
        ocr = payload["ocr"]
        retry = payload["retry"]
        cost = payload["cost"]
        top_reasons = list(retry.get("reasons", {}).items())[:5]

        rows = "\n".join(
            f"<tr><td>{d['date']}</td><td>{d['total_runs']}</td><td>{d['success_rate']:.1f}%</td><td>{d['avg_duration']:.1f}s</td><td>${cost['daily'][i]['total_cost_usd']:.4f}</td></tr>"
            for i, d in enumerate(pipeline.get("daily", []))
        )
        reasons_html = "".join(f"<li>{k}: {v}</li>" for k, v in top_reasons) or "<li>Yok</li>"

        return f"""<!doctype html>
<html lang="tr">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Observability Dashboard</title>
  <style>
    body {{ font-family: Segoe UI, Arial, sans-serif; margin: 24px; background: #f6f8fb; color: #1f2937; }}
    h1 {{ margin: 0 0 8px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; margin: 16px 0 20px; }}
    .card {{ background: #fff; border-radius: 10px; padding: 14px; box-shadow: 0 1px 4px rgba(0,0,0,.08); }}
    .k {{ font-size: 12px; color: #6b7280; }}
    .v {{ font-size: 22px; font-weight: 700; margin-top: 4px; }}
    table {{ width: 100%; border-collapse: collapse; background: #fff; border-radius: 10px; overflow: hidden; }}
    th, td {{ border-bottom: 1px solid #e5e7eb; padding: 10px; text-align: left; font-size: 14px; }}
    th {{ background: #eef2ff; }}
  </style>
</head>
<body>
  <h1>Merkezi Gözlemlenebilirlik Dashboard</h1>
  <div class="k">Üretim zamanı: {payload['generated_at']}</div>
  <div class="grid">
    <div class="card"><div class="k">OCR Verified Rate</div><div class="v">{ocr.get('final_ocr_verified_rate', 0):.1f}%</div></div>
    <div class="card"><div class="k">Ortalama Pipeline Süresi</div><div class="v">{pipeline.get('avg_duration_window', 0):.1f}s</div></div>
    <div class="card"><div class="k">Toplam Maliyet ({payload['window_days']}g)</div><div class="v">${cost.get('total_cost_window_usd', 0):.4f}</div></div>
    <div class="card"><div class="k">Maliyet / Video</div><div class="v">${cost.get('cost_per_video_usd', 0):.4f}</div></div>
  </div>
  <h2>Günlük Özet</h2>
  <table>
    <thead><tr><th>Tarih</th><th>Run</th><th>Başarı</th><th>Ortalama Süre</th><th>Maliyet</th></tr></thead>
    <tbody>{rows}</tbody>
  </table>
  <h2>En Sık Retry Nedenleri</h2>
  <ul>{reasons_html}</ul>
</body>
</html>
"""
