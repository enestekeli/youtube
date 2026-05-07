"""
14-day YouTube diagnosis report generator.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from statistics import mean
from typing import Any
from zoneinfo import ZoneInfo


from config.settings import settings
from modules.analytics_client import YouTubeAnalyticsClient


ISTANBUL_TZ = ZoneInfo("Europe/Istanbul")


@dataclass
class DailyPipelineStats:
    runs: int = 0
    success_rate: float = 0.0
    avg_ocr_duration: float = 0.0
    avg_render_duration: float = 0.0
    video_count: int = 0


class YouTube14DayDiagnoser:
    def __init__(self) -> None:
        self.client = YouTubeAnalyticsClient()
        self.root_dir = settings.root_dir
        self.metrics_dir = self.root_dir / "metrics"
        self.analytics_db = self.root_dir / "analytics.db"
        self.reports_dir = self.root_dir / "reports"

    def _window_dates(self, days: int = 14) -> tuple[list[str], str, str]:
        today = datetime.now(ISTANBUL_TZ).date()
        start = today - timedelta(days=days - 1)
        dates = [(start + timedelta(days=i)).isoformat() for i in range(days)]
        return dates, dates[0], dates[-1]

    def _require_token(self) -> None:
        dedicated = self.root_dir / "youtube_analytics_token.json"
        legacy = self.root_dir / "token.json"
        if not dedicated.exists() and not legacy.exists():
            raise RuntimeError(
                "YouTube Analytics token bulunamadi. "
                "Once `python scripts/setup_youtube_analytics_oauth.py` calistirin."
            )

    @staticmethod
    def _rows_to_daily_map(response: dict[str, Any]) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        headers = [h.get("name") for h in response.get("columnHeaders", [])]
        rows = response.get("rows", []) or []
        for row in rows:
            day = str(row[0])
            item: dict[str, Any] = {}
            for idx, name in enumerate(headers[1:], start=1):
                item[name] = row[idx] if idx < len(row) else None
            out[day] = item
        return out

    def _fetch_youtube_daily(self, start_date: str, end_date: str) -> tuple[dict[str, dict[str, Any]], str | None]:
        core = self.client.query_channel_report(
            start_date=start_date,
            end_date=end_date,
            metrics="views,averageViewDuration,averageViewPercentage",
            dimensions="day",
            sort="day",
        )
        if not core:
            raise RuntimeError("YouTube Analytics API sorgusu basarisiz oldu.")

        merged = self._rows_to_daily_map(core)
        impressions_note: str | None = None

        try:
            impressions = self.client.query_channel_report(
                start_date=start_date,
                end_date=end_date,
                metrics="impressions,impressionsCtr",
                dimensions="day",
                sort="day",
            )
            imp_map = self._rows_to_daily_map(impressions or {})
            for day, stats in merged.items():
                imp = imp_map.get(day, {})
                stats["impressions"] = imp.get("impressions")
                stats["impressionsCtr"] = imp.get("impressionsCtr")
        except Exception as e:
            error_text = str(e)
            if "Unknown identifier (impressions)" in error_text or "Unknown identifier (impressionsCtr)" in error_text:
                impressions_note = "Bu kanal/token kombinasyonunda impressions/CTR API ile alinamiyor."
                for stats in merged.values():
                    stats["impressions"] = "unavailable"
                    stats["impressionsCtr"] = "unavailable"
            else:
                raise

        return merged, impressions_note

    def _load_pipeline_stats(self, day_list: list[str]) -> dict[str, DailyPipelineStats]:
        stats = {d: DailyPipelineStats() for d in day_list}

        for day in day_list:
            path = self.metrics_dir / f"metrics_{day}.jsonl"
            if not path.exists():
                continue

            runs = 0
            success = 0
            ocr_durations: list[float] = []
            render_durations: list[float] = []

            with path.open("r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        continue

                    runs += 1
                    if row.get("status") == "success":
                        success += 1
                    if isinstance(row.get("ocr_duration"), (int, float)):
                        ocr_durations.append(float(row["ocr_duration"]))
                    if isinstance(row.get("video_render_duration"), (int, float)):
                        render_durations.append(float(row["video_render_duration"]))

            if runs:
                stats[day].runs = runs
                stats[day].success_rate = (success / runs) * 100.0
                stats[day].avg_ocr_duration = mean(ocr_durations) if ocr_durations else 0.0
                stats[day].avg_render_duration = mean(render_durations) if render_durations else 0.0

        if self.analytics_db.exists():
            conn = sqlite3.connect(self.analytics_db)
            try:
                cur = conn.cursor()
                cur.execute(
                    """
                    SELECT substr(timestamp, 1, 10) AS day, COUNT(*)
                    FROM videos
                    WHERE day >= ? AND day <= ?
                    GROUP BY day
                    """,
                    (day_list[0], day_list[-1]),
                )
                for day, count in cur.fetchall():
                    if day in stats:
                        stats[day].video_count = int(count or 0)
            finally:
                conn.close()

        return stats

    @staticmethod
    def _detect_view_anomalies(day_order: list[str], youtube_daily: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        anomalies: list[dict[str, Any]] = []
        views_seq: list[tuple[str, float]] = []
        for d in day_order:
            v = youtube_daily.get(d, {}).get("views")
            if isinstance(v, (int, float)):
                views_seq.append((d, float(v)))

        for idx in range(7, len(views_seq)):
            day, cur_views = views_seq[idx]
            baseline = mean(v for _, v in views_seq[idx - 7:idx])
            if baseline <= 0:
                continue
            drop_pct = ((cur_views - baseline) / baseline) * 100.0
            if drop_pct <= -25.0:
                anomalies.append(
                    {
                        "type": "baseline_7d",
                        "date": day,
                        "views": int(cur_views),
                        "baseline_7d": round(baseline, 2),
                        "drop_pct_vs_prev_7d": round(drop_pct, 2),
                    }
                )

        # Fallback anomaly mode: sharp day-over-day drop
        for idx in range(1, len(views_seq)):
            day, cur_views = views_seq[idx]
            prev_day, prev_views = views_seq[idx - 1]
            if prev_views <= 0:
                continue
            dod_pct = ((cur_views - prev_views) / prev_views) * 100.0
            if dod_pct <= -25.0 and not any(a.get("date") == day for a in anomalies):
                anomalies.append(
                    {
                        "type": "day_over_day",
                        "date": day,
                        "views": int(cur_views),
                        "prev_day": prev_day,
                        "prev_day_views": int(prev_views),
                        "drop_pct_vs_prev_day": round(dod_pct, 2),
                    }
                )
        return anomalies

    @staticmethod
    def _content_drift_signals(start_date: str, end_date: str, db_path: Path) -> dict[str, Any]:
        if not db_path.exists():
            return {"suspicious_titles": 0, "examples": []}

        suspicious_keywords = ("stephen curry", "nba", "nfl", "football", "soccer", "cricket", "goat")
        examples: list[dict[str, str]] = []
        count = 0
        conn = sqlite3.connect(db_path)
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT timestamp, movie_title, metadata_title
                FROM videos
                WHERE substr(timestamp,1,10) >= ? AND substr(timestamp,1,10) <= ?
                ORDER BY timestamp DESC
                """,
                (start_date, end_date),
            )
            for ts, movie_title, metadata_title in cur.fetchall():
                text = f"{movie_title or ''} {metadata_title or ''}".lower()
                if any(k in text for k in suspicious_keywords):
                    count += 1
                    if len(examples) < 5:
                        examples.append(
                            {
                                "timestamp": str(ts),
                                "movie_title": str(movie_title or ""),
                                "metadata_title": str(metadata_title or ""),
                            }
                        )
        finally:
            conn.close()

        return {"suspicious_titles": count, "examples": examples}

    @staticmethod
    def _build_root_cause_summary(
        anomalies: list[dict[str, Any]],
        youtube_daily: dict[str, dict[str, Any]],
        pipeline_daily: dict[str, DailyPipelineStats],
        drift: dict[str, Any],
    ) -> list[str]:
        findings: list[str] = []
        if anomalies:
            first = anomalies[0]
            if first.get("type") == "baseline_7d":
                findings.append(
                    f"Izlenme kirilimi: {first['date']} gununde views, onceki 7 gun ortalamasina gore "
                    f"{first['drop_pct_vs_prev_7d']}% degisti."
                )
            else:
                findings.append(
                    f"Izlenme kirilimi: {first['date']} gununde views, onceki gun ({first['prev_day']}) ile "
                    f"karsilastirildiginda {first['drop_pct_vs_prev_day']}% degisti."
                )
            day = first["date"]
            y = youtube_daily.get(day, {})
            findings.append(
                f"Retention sinyali ({day}): avg_view_duration={y.get('averageViewDuration')} sn, "
                f"avg_view_percentage={y.get('averageViewPercentage')}%."
            )

        if pipeline_daily:
            max_ocr_day = max(pipeline_daily.items(), key=lambda x: x[1].avg_ocr_duration if x[1] else 0.0)[0]
            max_ocr = pipeline_daily[max_ocr_day].avg_ocr_duration
            if max_ocr > 0:
                findings.append(f"Pipeline yuklenmesi: en yuksek ortalama OCR suresi {max_ocr_day} tarihinde {max_ocr:.1f} sn.")

        suspicious = int(drift.get("suspicious_titles", 0) or 0)
        if suspicious > 0:
            findings.append(f"Icerik sapmasi sinyali: aralikta {suspicious} adet supheli baslik bulundu.")

        return findings

    def run(self, days: int = 14) -> dict[str, Any]:
        self._require_token()
        day_list, start_date, end_date = self._window_dates(days=days)

        youtube_daily, impressions_note = self._fetch_youtube_daily(start_date=start_date, end_date=end_date)
        pipeline_daily = self._load_pipeline_stats(day_list=day_list)
        anomalies = self._detect_view_anomalies(day_order=day_list, youtube_daily=youtube_daily)
        drift = self._content_drift_signals(start_date=start_date, end_date=end_date, db_path=self.analytics_db)

        merged_daily: list[dict[str, Any]] = []
        for day in day_list:
            y = youtube_daily.get(day, {})
            p = pipeline_daily.get(day, DailyPipelineStats())
            views = y.get("views")
            videos = p.video_count
            views_per_video = (float(views) / videos) if isinstance(views, (int, float)) and videos > 0 else None
            merged_daily.append(
                {
                    "date": day,
                    "views": views,
                    "impressions": y.get("impressions", "unavailable"),
                    "ctr": y.get("impressionsCtr", "unavailable"),
                    "avg_view_duration_sec": y.get("averageViewDuration"),
                    "avg_view_percentage": y.get("averageViewPercentage"),
                    "videos_produced": videos,
                    "pipeline_runs": p.runs,
                    "pipeline_success_rate": round(p.success_rate, 2),
                    "avg_ocr_duration_sec": round(p.avg_ocr_duration, 2),
                    "avg_render_duration_sec": round(p.avg_render_duration, 2),
                    "views_per_video": round(views_per_video, 2) if views_per_video is not None else None,
                }
            )

        findings = self._build_root_cause_summary(
            anomalies=anomalies,
            youtube_daily=youtube_daily,
            pipeline_daily=pipeline_daily,
            drift=drift,
        )

        report = {
            "generated_at": datetime.now(ISTANBUL_TZ).isoformat(),
            "timezone": "Europe/Istanbul",
            "window_days": days,
            "start_date": start_date,
            "end_date": end_date,
            "impressions_ctr_note": impressions_note,
            "daily": merged_daily,
            "anomalies": anomalies,
            "content_drift": drift,
            "findings": findings,
        }
        return report

    def write_reports(self, report: dict[str, Any]) -> tuple[Path, Path]:
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(ISTANBUL_TZ).strftime("%Y%m%d")
        json_path = self.reports_dir / f"youtube_14d_diagnosis_{stamp}.json"
        md_path = self.reports_dir / f"youtube_14d_diagnosis_{stamp}.md"

        json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        md_path.write_text(self._to_markdown(report), encoding="utf-8")
        return json_path, md_path

    @staticmethod
    def _to_markdown(report: dict[str, Any]) -> str:
        lines: list[str] = []
        lines.append("# YouTube 14-Day Diagnosis")
        lines.append("")
        lines.append(f"- Window: {report['start_date']} -> {report['end_date']}")
        lines.append(f"- Generated: {report['generated_at']}")
        if report.get("impressions_ctr_note"):
            lines.append(f"- Note: {report['impressions_ctr_note']}")
        lines.append("")
        lines.append("## Findings")
        for finding in report.get("findings", []):
            lines.append(f"- {finding}")
        if not report.get("findings"):
            lines.append("- No critical anomaly detected in available data.")
        lines.append("")
        lines.append("## Daily Metrics")
        lines.append("")
        lines.append("| Date | Views | Impressions | CTR | Avg View Duration (s) | Avg View % | Videos Produced | Success Rate | Views/Video |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
        for row in report.get("daily", []):
            lines.append(
                f"| {row['date']} | {row['views']} | {row['impressions']} | {row['ctr']} | "
                f"{row['avg_view_duration_sec']} | {row['avg_view_percentage']} | {row['videos_produced']} | "
                f"{row['pipeline_success_rate']}% | {row['views_per_video']} |"
            )
        lines.append("")
        lines.append("## Anomalies")
        anomalies = report.get("anomalies", [])
        if anomalies:
            for a in anomalies:
                if a.get("type") == "baseline_7d":
                    lines.append(
                        f"- {a['date']}: views={a['views']}, baseline_7d={a['baseline_7d']}, "
                        f"delta={a['drop_pct_vs_prev_7d']}%"
                    )
                else:
                    lines.append(
                        f"- {a['date']}: views={a['views']}, prev_day={a['prev_day_views']} "
                        f"({a['prev_day']}), delta={a['drop_pct_vs_prev_day']}%"
                    )
        else:
            lines.append("- No >25% negative view anomaly found against previous 7-day baseline.")
        return "\n".join(lines) + "\n"
