"""
Prompt Validation & Consistency Framework.
Ensures prompt quality and prevents drift across experiments.

Features:
- Template validation
- Variable injection verification
- Length constraints
- A/B test variant consistency
- Version control for prompts
"""

import re
import hashlib
from typing import Dict, List, Optional, Set
from dataclasses import dataclass
from pathlib import Path
from loguru import logger

from config.settings import settings


@dataclass
class PromptTemplate:
    """Validated prompt template with metadata."""
    name: str
    template: str
    required_vars: Set[str]
    optional_vars: Set[str]
    min_length: int
    max_length: int
    version: str
    hash: str


class PromptValidator:
    """
    Validates prompt templates and ensures consistency.

    Usage:
        validator = PromptValidator()
        validator.register_template("trivia", settings.trivia_prompt_template)
        prompt = validator.render("trivia", title="Inception", hook_instruction="...")
    """

    def __init__(self):
        self.templates: Dict[str, PromptTemplate] = {}
        self._version_history: Dict[str, List[str]] = {}

    def register_template(
        self,
        name: str,
        template: str,
        required_vars: Optional[Set[str]] = None,
        optional_vars: Optional[Set[str]] = None,
        min_length: int = None,
        max_length: int = None,
        version: str = "1.0"
    ) -> PromptTemplate:
        """
        Register and validate a prompt template.

        Args:
            name: Unique identifier for template
            template: Template string with {var} placeholders
            required_vars: Variables that MUST be provided
            optional_vars: Variables that MAY be provided
            min_length: Minimum rendered prompt length
            max_length: Maximum rendered prompt length
            version: Semantic version (e.g., "1.0", "2.1")

        Returns:
            Validated PromptTemplate

        Raises:
            ValidationError: If template is invalid
        """
        if min_length is None:
            min_length = int(settings.prompt_template_min_length_default)
        if max_length is None:
            max_length = int(settings.prompt_template_max_length_default)

        # Auto-detect variables from template
        detected_vars = set(re.findall(r'\{(\w+)\}', template))

        if required_vars is None:
            required_vars = detected_vars

        if optional_vars is None:
            optional_vars = set()

        # Validate: all detected vars should be either required or optional
        unknown_vars = detected_vars - required_vars - optional_vars
        if unknown_vars:
            logger.warning(
                f"Template '{name}' contains undeclared variables: {unknown_vars}. "
                f"Adding to required_vars."
            )
            required_vars.update(unknown_vars)

        # Generate hash for version tracking
        template_hash = hashlib.sha256(template.encode()).hexdigest()[:12]

        # Check if template changed
        if name in self.templates:
            old_hash = self.templates[name].hash
            if old_hash != template_hash:
                logger.warning(
                    f"Prompt '{name}' changed! Old hash: {old_hash}, New hash: {template_hash}"
                )
                # Track version history
                if name not in self._version_history:
                    self._version_history[name] = []
                self._version_history[name].append(old_hash)

        prompt_template = PromptTemplate(
            name=name,
            template=template,
            required_vars=required_vars,
            optional_vars=optional_vars,
            min_length=min_length,
            max_length=max_length,
            version=version,
            hash=template_hash
        )

        self.templates[name] = prompt_template
        logger.info(f"Registered prompt template '{name}' (v{version}, hash: {template_hash})")

        return prompt_template

    def render(
        self,
        name: str,
        **kwargs
    ) -> str:
        """
        Render a prompt template with variables.

        Args:
            name: Template name
            **kwargs: Template variables

        Returns:
            Rendered prompt string

        Raises:
            ValidationError: If template not found or variables missing
        """
        if name not in self.templates:
            raise ValidationError(f"Template '{name}' not registered")

        template_obj = self.templates[name]

        # Check required variables
        missing_vars = template_obj.required_vars - set(kwargs.keys())
        if missing_vars:
            raise ValidationError(
                f"Template '{name}' missing required variables: {missing_vars}"
            )

        # Render template
        try:
            rendered = template_obj.template.format(**kwargs)
        except KeyError as e:
            raise ValidationError(f"Template rendering failed: {e}")

        # Validate length
        if len(rendered) < template_obj.min_length:
            raise ValidationError(
                f"Rendered prompt too short ({len(rendered)} < {template_obj.min_length})"
            )

        if len(rendered) > template_obj.max_length:
            raise ValidationError(
                f"Rendered prompt too long ({len(rendered)} > {template_obj.max_length})"
            )

        logger.debug(
            f"Rendered prompt '{name}': {len(rendered)} chars "
            f"(hash: {template_obj.hash})"
        )

        return rendered

    def validate_ab_variants(
        self,
        base_template: str,
        variants: Dict[str, str]
    ) -> bool:
        """
        Validate A/B test variants for consistency.

        Ensures:
        - Variants use same variables
        - Similar length distribution
        - No duplicate variants

        Args:
            base_template: Base template string
            variants: Dict of variant_name -> variant_instruction

        Returns:
            True if valid
        """
        # Check for duplicates
        seen_hashes = {}
        for variant_name, variant_text in variants.items():
            variant_hash = hashlib.md5(variant_text.encode()).hexdigest()

            if variant_hash in seen_hashes:
                logger.error(
                    f"Duplicate variant detected: '{variant_name}' == '{seen_hashes[variant_hash]}'"
                )
                return False

            seen_hashes[variant_hash] = variant_name

        # Check length distribution
        lengths = [len(v) for v in variants.values()]
        avg_length = sum(lengths) / len(lengths)
        max_deviation = max(abs(length_value - avg_length) for length_value in lengths)

        max_dev_ratio = float(settings.prompt_ab_max_deviation_ratio)
        if max_deviation > avg_length * max_dev_ratio:
            logger.warning(
                f"Large length variation in variants: avg={avg_length:.0f}, "
                f"max_deviation={max_deviation:.0f}"
            )

        logger.info(f"Validated {len(variants)} A/B test variants")
        return True

    def export_templates(self, output_path: Optional[Path] = None) -> Dict:
        """
        Export all templates for version control.

        Useful for:
        - Prompt engineering documentation
        - CI/CD validation
        - Rollback capability
        """
        if output_path is None:
            output_path = settings.root_dir / "prompt_templates.json"

        export_data = {
            "templates": {
                name: {
                    "template": tmpl.template,
                    "required_vars": list(tmpl.required_vars),
                    "optional_vars": list(tmpl.optional_vars),
                    "min_length": tmpl.min_length,
                    "max_length": tmpl.max_length,
                    "version": tmpl.version,
                    "hash": tmpl.hash
                }
                for name, tmpl in self.templates.items()
            },
            "version_history": self._version_history
        }

        import json
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(export_data, f, indent=2)

        logger.info(f"Exported {len(self.templates)} templates to {output_path}")
        return export_data


class ValidationError(Exception):
    """Raised when prompt validation fails."""
    pass


# Global prompt validator instance
_prompt_validator: Optional[PromptValidator] = None


def get_prompt_validator() -> PromptValidator:
    """Get singleton prompt validator."""
    global _prompt_validator
    if _prompt_validator is None:
        _prompt_validator = PromptValidator()

        # Register default templates from settings
        _prompt_validator.register_template(
            name="trivia",
            template=settings.trivia_prompt_template,
            required_vars={"title", "hook_instruction", "overview", "facts_block"},
            min_length=int(settings.prompt_trivia_min_length),
            max_length=int(settings.prompt_trivia_max_length),
            version="4.0"
        )

        # Validate A/B test variants
        from src.modules.content import ContentGenerator
        _prompt_validator.validate_ab_variants(
            base_template=settings.trivia_prompt_template,
            variants=ContentGenerator.HOOK_VARIANTS
        )

    return _prompt_validator


# Example usage in content.py:
# validator = get_prompt_validator()
# prompt = validator.render("trivia", title=title, hook_instruction=hook_instruction)
