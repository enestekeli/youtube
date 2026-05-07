"""
A/B Testing Framework
"""
import random
from typing import Dict
from dataclasses import dataclass
from loguru import logger
import json
from config.settings import settings

@dataclass
class Experiment:
    name: str
    variants: Dict[str, float] # Variant name -> weight (0.0 - 1.0)
    
    def normalize_weights(self):
        """Ensure weights sum to 1.0"""
        total = sum(self.variants.values())
        if total <= 0:
            count = len(self.variants)
            for k in self.variants:
                self.variants[k] = 1.0 / count
        else:
            for k in self.variants:
                self.variants[k] /= total

class ExperimentManager:
    """
    Manages A/B tests and variant selection with persistence.
    """
    
    def __init__(self):
        self.experiments: Dict[str, Experiment] = {}
        self.config_path = settings.data_dir / "experiments.json"
        
        # 1. Initialize hardcoded defaults first
        self._init_defaults()
        
        # 2. Override with persisted data if available
        self.load_experiments()
        
    def _init_defaults(self):
        # Experiment: Viral Hook Style
        self.register_experiment(
            "viral_hook_style",
            {
                "direct_question": 0.40,
                "false_assumption": 0.35,
                "shock_value": 0.20,
                "specific_number": 0.05,
            }
        )
        
        # Experiment: Thumbnail Style
        self.register_experiment(
            "thumbnail_style",
            {
                "dramatic": 0.55,
                "pop": 0.40,
                "clean": 0.05,
            }
        )

        # Experiment: Title Style (CTR optimization)
        self.register_experiment(
            "title_style",
            {
                "negative_title": 0.45,     # Retention/CTR baseline winner
                "curiosity_title": 0.30,    # Secondary strong performer
                "question_title": 0.15,     # Keep exploration but reduced exposure
                "list_title": 0.05,         # Lower due weaker fit in current niche
                "vs_title": 0.05,           # Lower due ambiguity risk
            }
        )

        # Experiment: TTS Voice (retention via voice quality)
        self.register_experiment(
            "tts_voice",
            {
                "guy": 0.55,        # 55% - en-US-GuyNeural (energetic, YouTube)
                "ryan": 0.45,       # 45% - en-GB-RyanNeural (British, premium)
            }
        )

        # Experiment: Description Style (SEO + engagement)
        self.register_experiment(
            "description_style",
            {
                "question_desc": 0.30,    # 30% - ends with question
                "story_desc": 0.25,       # 25% - mini-story format
                "teaser_desc": 0.25,      # 25% - cliffhanger
                "bullet_desc": 0.20,      # 20% - emoji bullet points
            }
        )

    def register_experiment(self, name: str, variants: Dict[str, float]):
        """Register a new experiment with weighted variants"""
        # Only register if not already present (keeps persistence priority)
        if name not in self.experiments:
            self.experiments[name] = Experiment(name=name, variants=variants)

    def get_variant(self, experiment_name: str) -> str:
        """Get a variant for the given experiment based on weights"""
        exp = self.experiments.get(experiment_name)
        if not exp:
            return "control"

        variants = dict(exp.variants)
        if experiment_name == "viral_hook_style":
            blocked = {v.lower() for v in settings.blocked_hook_variants}
            variants = {k: w for k, w in variants.items() if k.lower() not in blocked}
            if not variants:
                logger.warning("All viral_hook_style variants are blocked, falling back to direct_question.")
                return "direct_question"

        # Weighted random selection
        variant = random.choices(
            list(variants.keys()),
            weights=list(variants.values()),
            k=1
        )[0]
        
        logger.debug(f"A/B Test '{experiment_name}': Assigned variant '{variant}'")
        return variant

    def update_weights(self, experiment_name: str, new_weights: Dict[str, float]):
        """Update weights for an experiment and save to disk"""
        if experiment_name in self.experiments:
            exp = self.experiments[experiment_name]
            exp.variants = new_weights
            exp.normalize_weights()
            self.save_experiments()
            logger.info(f"Updated weights for {experiment_name}: {exp.variants}")

    def load_experiments(self):
        """Load experiment weights from JSON, merging with code-defined defaults.

        Merge strategy:
        - Known variants (in code AND in file): use saved weight
        - New variants (in code, missing from file): keep default weight
        - Removed variants (in file, not in code): pruned silently
        """
        if not self.config_path.exists():
            return

        try:
            with open(self.config_path, "r") as f:
                data = json.load(f)

            for name, saved_variants in data.items():
                if name not in self.experiments:
                    continue
                exp = self.experiments[name]
                # Merge: start from code defaults, override with saved weights
                # for variants that still exist in code (prunes removed variants).
                for variant_name, weight in saved_variants.items():
                    if variant_name in exp.variants:
                        exp.variants[variant_name] = weight
                exp.normalize_weights()

            logger.info(f"Loaded {len(data)} experiments from {self.config_path}")
        except Exception as e:
            logger.warning(f"Failed to load experiments: {e}")

    def save_experiments(self):
        """Save current weights to JSON atomically (tmp → replace)."""
        tmp_path = self.config_path.with_suffix(".tmp")
        try:
            data = {name: exp.variants for name, exp in self.experiments.items()}
            tmp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            tmp_path.replace(self.config_path)
            logger.info(f"Saved experiments to {self.config_path}")
        except Exception as e:
            logger.error(f"Failed to save experiments: {e}")
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass
