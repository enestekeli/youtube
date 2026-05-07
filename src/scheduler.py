"""
Scheduler for automated daily runs
"""

import asyncio
from datetime import datetime
import random
import time
import json
from pathlib import Path

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from loguru import logger

from config.settings import settings
from orchestrator import ShortsOrchestrator
from modules.monitoring import AlertManager
from modules.analytics import AnalyticsTracker


class ShortsScheduler:
    """Scheduler for automated pipeline execution"""
    
    def __init__(self):
        self.scheduler = BlockingScheduler()
        self.orchestrator = ShortsOrchestrator()
        self.alert_manager = AlertManager()
        self.analytics = AnalyticsTracker()
        self._consecutive_failures = 0

    def _write_report(self, report_type: str, payload: dict) -> Path:
        reports_dir = settings.log_dir / "analytics_reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_path = reports_dir / f"{report_type}_{stamp}.json"
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        return report_path

    def _run_analytics_reports(self, *, reason: str) -> None:
        if not bool(getattr(settings, "analytics_auto_report_enabled", True)):
            return

        stats = self.analytics.get_stats()
        daily_report = {
            "generated_at": datetime.now().isoformat(),
            "reason": reason,
            "period": "daily",
            "stats": stats,
        }
        daily_path = self._write_report("daily", daily_report)
        logger.info(f"Daily analytics report generated: {daily_path}")

        weekday = datetime.now().weekday()
        weekly_enabled = bool(getattr(settings, "analytics_weekly_report_enabled", True))
        weekly_day = int(getattr(settings, "analytics_weekly_report_weekday", 0))
        if weekly_enabled and weekday == weekly_day:
            weekly_report = {
                "generated_at": datetime.now().isoformat(),
                "reason": reason,
                "period": "weekly",
                "stats": stats,
            }
            weekly_path = self._write_report("weekly", weekly_report)
            logger.info(f"Weekly analytics report generated: {weekly_path}")
            self.alert_manager.send_ops_alert(
                f"Weekly analytics report generated: {weekly_path}",
                severity="INFO",
            )
    
    def _run_pipeline_sync(self):
        """Synchronous wrapper for async pipeline"""
        logger.info(f"Scheduled run triggered at {datetime.now()}")

        # Apply jitter around the base schedule time if configured
        jmin = max(0, int(getattr(settings, "schedule_jitter_min", 0)))
        jmax = max(jmin, int(getattr(settings, "schedule_jitter_max", 0)))
        if jmax > 0:
            jitter = random.choice([-1, 1]) * random.randint(jmin, jmax)
            delay_minutes = jmax + jitter  # 0..2*jmax
            if delay_minutes > 0:
                logger.info(f"Applying schedule jitter: {jitter:+d} min (sleep {delay_minutes} min)")
                time.sleep(delay_minutes * 60)
        
        try:
            result = asyncio.run(self.orchestrator.run_pipeline())
            logger.success(f"Scheduled run completed: {result}")
            self._consecutive_failures = 0
            self._run_analytics_reports(reason="scheduled_success")

        except Exception as e:
            self._consecutive_failures += 1
            logger.error(f"Scheduled run failed: {e}")
            self.alert_manager.alert_failure(
                e,
                context={
                    "source": "Scheduler",
                    "job": "daily_shorts_generation",
                    "failure_streak": self._consecutive_failures,
                },
            )
            self._run_analytics_reports(reason="scheduled_failure")

            escalation_enabled = bool(getattr(settings, "scheduler_failure_escalation_enabled", True))
            escalation_streak = int(getattr(settings, "scheduler_failure_escalation_streak", 2))
            if escalation_enabled and self._consecutive_failures >= escalation_streak:
                self.alert_manager.send_ops_alert(
                    (
                        "CRITICAL scheduler escalation: "
                        f"{self._consecutive_failures} consecutive failures "
                        "(pipeline will not retry until next schedule tick)."
                    ),
                    severity="CRITICAL",
                )
    
    def _schedule_next_random_run(self):
        """
        Her çalıştırmadan sonra bir sonraki çalıştırmayı rastgele bir zamana planlar.
        Hedef: her 3 saatte bir, ama tam saate değil rastgele bir dakikada.
        """
        from datetime import timedelta
        from apscheduler.triggers.date import DateTrigger

        base_hours = int(getattr(settings, "schedule_interval_hours", 3))
        # base_hours ± %25 aralığında rastgele bir gecikme seç
        min_seconds = int(base_hours * 3600 * 0.75)
        max_seconds = int(base_hours * 3600 * 1.25)
        delay_seconds = random.randint(min_seconds, max_seconds)
        next_run = datetime.now() + timedelta(seconds=delay_seconds)

        hours, remainder = divmod(delay_seconds, 3600)
        minutes = remainder // 60
        logger.info(
            f"Next run scheduled at {next_run.strftime('%H:%M')} "
            f"(in {hours}h {minutes}m)"
        )

        self.scheduler.add_job(
            self._run_and_reschedule,
            trigger=DateTrigger(run_date=next_run),
            id="shorts_generation",
            name="YouTube Shorts Generation (random interval)",
            replace_existing=True,
        )

    def _run_and_reschedule(self):
        """Pipeline'ı çalıştır, bitince bir sonraki rastgele zamanı planla."""
        self._run_pipeline_sync()
        self._schedule_next_random_run()

    def start(self):
        """Start the scheduler"""
        interval_hours = int(getattr(settings, "schedule_interval_hours", 0))

        if interval_hours > 0:
            # ── Rastgele interval modu: her ~N saatte bir, rastgele dakikada ──
            # İlk çalıştırmayı da rastgele bir zamana koy (0 - base_hours arası)
            from datetime import timedelta
            from apscheduler.triggers.date import DateTrigger

            first_delay = random.randint(0, interval_hours * 3600)
            first_run = datetime.now() + timedelta(seconds=first_delay)
            fh, fr = divmod(first_delay, 3600)
            fm = fr // 60
            logger.info(
                f"Scheduler started. Base interval: {interval_hours}h (±25%). "
                f"First run in {fh}h {fm}m at {first_run.strftime('%H:%M')}."
            )

            self.scheduler.add_job(
                self._run_and_reschedule,
                trigger=DateTrigger(run_date=first_run),
                id="shorts_generation",
                name="YouTube Shorts Generation (random interval)",
                replace_existing=True,
            )
        else:
            # ── Günlük cron modu: belirli saatte bir kez çalış ───────────────
            jmin = max(0, int(getattr(settings, "schedule_jitter_min", 0)))
            jmax = max(jmin, int(getattr(settings, "schedule_jitter_max", 0)))
            base_total = settings.schedule_hour * 60 + settings.schedule_minute
            trigger_total = (base_total - jmax) % (24 * 60) if jmax > 0 else base_total
            trigger_hour, trigger_minute = divmod(trigger_total, 60)

            trigger = CronTrigger(
                hour=trigger_hour,
                minute=trigger_minute,
            )
            self.scheduler.add_job(
                self._run_pipeline_sync,
                trigger=trigger,
                id="shorts_generation",
                name="Daily YouTube Shorts Generation",
                replace_existing=True,
            )

            if jmax > 0:
                logger.info(
                    "Scheduler started. Base time %02d:%02d with jitter +/- %d min (trigger at %02d:%02d)."
                    % (settings.schedule_hour, settings.schedule_minute, jmax, trigger_hour, trigger_minute)
                )
            else:
                logger.info(
                    f"Scheduler started. Will run daily at "
                    f"{settings.schedule_hour:02d}:{settings.schedule_minute:02d}"
                )

        logger.info("Press Ctrl+C to stop")
        
        try:
            self.scheduler.start()
        except (KeyboardInterrupt, SystemExit):
            logger.info("Scheduler stopped")
