"""
Real-time API Cost Tracking System.
Monitors and enforces budget limits across all paid APIs.

Supported APIs:
- OpenAI (GPT-4o-mini, TTS, Embeddings)
- ElevenLabs (TTS)
- Deepgram (Transcription)
- OCR.space (OCR)

Features:
- Real-time cost calculation
- Daily/monthly budget enforcement
- Cost breakdown by API
- Alert system for budget thresholds
"""

import json
from typing import Dict, Optional
from dataclasses import dataclass, asdict
from datetime import datetime
from loguru import logger

from config.settings import settings


@dataclass
class APICosts:
    """Current API pricing (as of January 2025)."""

    # OpenAI GPT-4o-mini
    gpt4o_mini_input: float = 0.150 / 1_000_000   # $0.150 per 1M input tokens
    gpt4o_mini_output: float = 0.600 / 1_000_000  # $0.600 per 1M output tokens

    # OpenAI TTS
    openai_tts_hd: float = 15.00 / 1_000_000      # $15 per 1M characters

    # OpenAI Embeddings
    text_embedding_small: float = 0.020 / 1_000_000  # $0.020 per 1M tokens

    # ElevenLabs (Pro tier)
    elevenlabs_tts: float = 0.30 / 1000           # $0.30 per 1000 characters

    # Deepgram (Pay-as-you-go)
    deepgram_base: float = 0.0043 / 60            # $0.0043 per minute

    # OCR.space (Free tier has limits, paid is $6/month for 25k/month)
    ocr_space_cost: float = 0.00024               # Approx $0.00024 per request ($6 / 25k)


@dataclass
class CostRecord:
    """Single cost tracking record."""
    timestamp: str
    run_id: str
    api_type: str
    units: float  # tokens, characters, minutes, requests
    cost_usd: float
    metadata: Dict = None


class CostTracker:
    """
    Real-time cost tracking and budget enforcement.

    Usage:
        tracker = get_cost_tracker()
        tracker.record_openai_call(input_tokens=100, output_tokens=50)
        daily_cost = tracker.get_daily_cost()
    """

    def __init__(self, daily_budget: float = None, monthly_budget: float = None):
        """
        Args:
            daily_budget: Daily spending limit in USD
            monthly_budget: Monthly spending limit in USD
        """
        if daily_budget is None:
            daily_budget = float(settings.cost_daily_budget_usd)
        if monthly_budget is None:
            monthly_budget = float(settings.cost_monthly_budget_usd)
        self.daily_budget = daily_budget
        self.monthly_budget = monthly_budget

        self.costs_dir = settings.root_dir / "costs"
        self.costs_dir.mkdir(exist_ok=True)

        self.pricing = APICosts()

        # Alert thresholds (percentage of budget)
        self.alert_thresholds = list(settings.cost_alert_thresholds_pct or [50, 75, 90, 95])
        self._alerts_sent = set()

    def record_openai_call(
        self,
        run_id: str,
        input_tokens: int,
        output_tokens: int,
        model: str = "gpt-4o-mini"
    ) -> float:
        """
        Record OpenAI API call cost.

        Returns:
            Cost in USD
        """
        input_cost = input_tokens * self.pricing.gpt4o_mini_input
        output_cost = output_tokens * self.pricing.gpt4o_mini_output
        total_cost = input_cost + output_cost

        self._save_record(CostRecord(
            timestamp=datetime.now().isoformat(),
            run_id=run_id,
            api_type="openai_gpt",
            units=input_tokens + output_tokens,
            cost_usd=total_cost,
            metadata={
                "model": model,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens
            }
        ))

        self._check_budget()
        return total_cost

    def record_tts_call(
        self,
        run_id: str,
        characters: int,
        provider: str = "openai"
    ) -> float:
        """
        Record TTS API call cost.

        Args:
            characters: Number of characters synthesized
            provider: "openai" or "elevenlabs"
        """
        if provider == "openai":
            cost = characters * self.pricing.openai_tts_hd
            api_type = "openai_tts"
        elif provider == "elevenlabs":
            cost = (characters / 1000) * self.pricing.elevenlabs_tts
            api_type = "elevenlabs_tts"
        else:
            cost = 0.0
            api_type = f"{provider}_tts"

        self._save_record(CostRecord(
            timestamp=datetime.now().isoformat(),
            run_id=run_id,
            api_type=api_type,
            units=characters,
            cost_usd=cost,
            metadata={"provider": provider}
        ))

        self._check_budget()
        return cost

    def record_embedding_call(
        self,
        run_id: str,
        tokens: int
    ) -> float:
        """Record OpenAI embeddings API call."""
        cost = tokens * self.pricing.text_embedding_small

        self._save_record(CostRecord(
            timestamp=datetime.now().isoformat(),
            run_id=run_id,
            api_type="openai_embeddings",
            units=tokens,
            cost_usd=cost,
            metadata={"model": "text-embedding-3-small"}
        ))

        self._check_budget()
        return cost

    def record_ocr_call(self, run_id: str) -> float:
        """Record OCR.space API call."""
        cost = self.pricing.ocr_space_cost

        self._save_record(CostRecord(
            timestamp=datetime.now().isoformat(),
            run_id=run_id,
            api_type="ocr_space",
            units=1,
            cost_usd=cost
        ))

        self._check_budget()
        return cost

    def record_deepgram_call(
        self,
        run_id: str,
        duration_seconds: float
    ) -> float:
        """Record Deepgram transcription call."""
        minutes = duration_seconds / 60.0
        cost = minutes * self.pricing.deepgram_base

        self._save_record(CostRecord(
            timestamp=datetime.now().isoformat(),
            run_id=run_id,
            api_type="deepgram",
            units=minutes,
            cost_usd=cost,
            metadata={"duration_seconds": duration_seconds}
        ))

        self._check_budget()
        return cost

    def _save_record(self, record: CostRecord):
        """Persist cost record to daily JSONL file."""
        date_str = datetime.now().strftime("%Y-%m-%d")
        cost_file = self.costs_dir / f"costs_{date_str}.jsonl"

        try:
            with open(cost_file, "a", encoding="utf-8") as f:
                json.dump(asdict(record), f)
                f.write("\n")
        except Exception as e:
            logger.error(f"Failed to save cost record: {e}")

    def get_daily_cost(self, date: Optional[str] = None) -> float:
        """Get total cost for a specific day."""
        if date is None:
            date = datetime.now().strftime("%Y-%m-%d")

        cost_file = self.costs_dir / f"costs_{date}.jsonl"

        if not cost_file.exists():
            return 0.0

        total = 0.0
        try:
            with open(cost_file, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        record = json.loads(line)
                        total += record.get("cost_usd", 0.0)
        except Exception as e:
            logger.error(f"Failed to calculate daily cost: {e}")

        return total

    def get_monthly_cost(self) -> float:
        """Get total cost for current month."""
        now = datetime.now()
        year_month = now.strftime("%Y-%m")

        total = 0.0
        for cost_file in self.costs_dir.glob("costs_*.jsonl"):
            if year_month in cost_file.stem:
                try:
                    with open(cost_file, "r", encoding="utf-8") as f:
                        for line in f:
                            if line.strip():
                                record = json.loads(line)
                                total += record.get("cost_usd", 0.0)
                except Exception as e:
                    logger.error(f"Failed to read cost file {cost_file}: {e}")

        return total

    def get_cost_breakdown(self, date: Optional[str] = None) -> Dict[str, float]:
        """Get cost breakdown by API type."""
        if date is None:
            date = datetime.now().strftime("%Y-%m-%d")

        cost_file = self.costs_dir / f"costs_{date}.jsonl"

        if not cost_file.exists():
            return {}

        breakdown = {}
        try:
            with open(cost_file, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        record = json.loads(line)
                        api_type = record.get("api_type", "unknown")
                        cost = record.get("cost_usd", 0.0)
                        breakdown[api_type] = breakdown.get(api_type, 0.0) + cost
        except Exception as e:
            logger.error(f"Failed to calculate breakdown: {e}")

        return breakdown

    def get_run_cost_summary(self, run_id: str, date: Optional[str] = None) -> Dict[str, object]:
        """
        Get per-run total and API breakdown.
        Returns: {"run_id": str, "total_cost_usd": float, "breakdown": {api: cost}}
        """
        if date is None:
            date = datetime.now().strftime("%Y-%m-%d")

        cost_file = self.costs_dir / f"costs_{date}.jsonl"
        if not cost_file.exists():
            return {"run_id": run_id, "total_cost_usd": 0.0, "breakdown": {}}

        breakdown: Dict[str, float] = {}
        total = 0.0
        try:
            with open(cost_file, "r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    record = json.loads(line)
                    if str(record.get("run_id", "")) != str(run_id):
                        continue
                    api_type = str(record.get("api_type", "unknown"))
                    cost = float(record.get("cost_usd", 0.0) or 0.0)
                    breakdown[api_type] = breakdown.get(api_type, 0.0) + cost
                    total += cost
        except Exception as e:
            logger.error(f"Failed to calculate run cost summary for {run_id}: {e}")

        return {
            "run_id": run_id,
            "total_cost_usd": float(total),
            "breakdown": breakdown,
        }

    def _check_budget(self):
        """Check if budget thresholds are exceeded and send alerts."""
        daily_cost = self.get_daily_cost()
        monthly_cost = self.get_monthly_cost()

        # Check daily budget
        daily_pct = (daily_cost / self.daily_budget) * 100 if self.daily_budget > 0 else 0
        for threshold in self.alert_thresholds:
            if daily_pct >= threshold and f"daily_{threshold}" not in self._alerts_sent:
                self._send_budget_alert("daily", threshold, daily_cost, self.daily_budget)
                self._alerts_sent.add(f"daily_{threshold}")

        # Check monthly budget
        monthly_pct = (monthly_cost / self.monthly_budget) * 100 if self.monthly_budget > 0 else 0
        for threshold in self.alert_thresholds:
            if monthly_pct >= threshold and f"monthly_{threshold}" not in self._alerts_sent:
                self._send_budget_alert("monthly", threshold, monthly_cost, self.monthly_budget)
                self._alerts_sent.add(f"monthly_{threshold}")

        # Hard stop at 100%
        if daily_pct >= 100:
            raise BudgetExceededError(f"Daily budget exceeded: ${daily_cost:.2f} / ${self.daily_budget:.2f}")
        if monthly_pct >= 100:
            raise BudgetExceededError(f"Monthly budget exceeded: ${monthly_cost:.2f} / ${self.monthly_budget:.2f}")

    def _send_budget_alert(self, period: str, threshold: int, current: float, limit: float):
        """Send budget alert to logs."""
        message = (
            f"⚠️ Budget Alert: {period.capitalize()} spending at {threshold}%\n"
            f"Current: ${current:.2f} / ${limit:.2f}"
        )

        logger.warning(message)


class BudgetExceededError(Exception):
    """Raised when budget limit is exceeded."""
    pass


# Global cost tracker instance
_cost_tracker: Optional[CostTracker] = None


def get_cost_tracker(
    daily_budget: float = None,
    monthly_budget: float = None
) -> CostTracker:
    """Get singleton cost tracker."""
    global _cost_tracker
    if _cost_tracker is None:
        _cost_tracker = CostTracker(
            daily_budget=daily_budget,
            monthly_budget=monthly_budget
        )
    return _cost_tracker
