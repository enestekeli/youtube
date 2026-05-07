"""
Tests for RetryPolicy decision matrix.
"""
import sys
import os
from unittest.mock import MagicMock

# Add src to path for imports
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from policies.retry_policy import RetryPolicy
from utils.exceptions import (
    TransientError, ConfigurationError, NetworkError, DuplicateContentError
)
from utils.failure_tracker import FailureTracker

class TestRetryPolicy:
    
    def setup_method(self):
        self.tracker = MagicMock(spec=FailureTracker)
        self.policy = RetryPolicy(tracker=self.tracker)
        # Mock max retries to 3
        self.policy.max_global_retries = 3

    def test_transient_error_retries(self):
        """Transient errors like NetworkError should trigger a retry."""
        error = NetworkError("Timeout")
        assert self.policy.should_retry(attempt=1, error=error) is True
        assert self.policy.should_retry(attempt=2, error=error) is True

    def test_content_quality_error_retries(self):
        """Content quality errors should trigger a retry (new clip)."""
        error = DuplicateContentError("Duplicate trivia")
        assert self.policy.should_retry(attempt=1, error=error) is True

    def test_permanent_error_fails_fast(self):
        """Permanent errors should NOT trigger a retry."""
        error = ConfigurationError("Missing API Key")
        assert self.policy.should_retry(attempt=1, error=error) is False

    def test_legacy_permanent_string_fails_fast(self):
        """Legacy string matching (e.g. '401 Unauthorized') should fail fast."""
        error = RuntimeError("401 Unauthorized access")
        assert self.policy.should_retry(attempt=1, error=error) is False

    def test_max_retries_limit(self):
        """Should allow exactly max_retries retries, then stop."""
        error = TransientError("Glitch")
        # attempt=3 -> allow retry to attempt 4 (third retry)
        assert self.policy.should_retry(attempt=3, error=error) is True
        # attempt=4 -> stop (retry budget exhausted)
        assert self.policy.should_retry(attempt=4, error=error) is False
        
    def test_generic_exception_retries(self):
        """Generic/Unknown exceptions should default to retry."""
        error = ValueError("Something weird happened")
        assert self.policy.should_retry(attempt=1, error=error) is True
