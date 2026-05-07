"""
Tests for AlertManager file logging.
"""
import shutil
from pathlib import Path

# Import from src
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from modules.monitoring import AlertManager
from config.settings import settings

class TestAlertManager:
    
    def setup_method(self):
        # Use a temporary log directory
        self.original_log_dir = settings.log_dir
        self.temp_log_dir = Path("tests/temp_logs")
        self.temp_log_dir.mkdir(parents=True, exist_ok=True)
        settings.log_dir = self.temp_log_dir
        
        self.alert_manager = AlertManager()
        # Clean up any existing failure log in temp dir
        if self.alert_manager.failure_log_path.exists():
            self.alert_manager.failure_log_path.unlink()

    def teardown_method(self):
        # Restore settings and clean up
        settings.log_dir = self.original_log_dir
        if self.temp_log_dir.exists():
            shutil.rmtree(self.temp_log_dir)

    def test_alert_failure_creates_log_file(self):
        """alert_failure should create failures.log and write the error."""
        error = RuntimeError("Test Failure")
        context = {"key": "value"}
        
        self.alert_manager.alert_failure(error, context)
        
        log_path = self.temp_log_dir / "failures.log"
        assert log_path.exists()
        
        content = log_path.read_text(encoding="utf-8")
        assert "FAILURE (RuntimeError): Test Failure" in content
        assert "Context: {'key': 'value'}" in content
        assert "-" * 50 in content

    def test_alert_success_does_not_log_to_failure_file(self):
        """alert_success should NOT write to failures.log."""
        self.alert_manager.alert_success("video.mp4", {})
        
        log_path = self.temp_log_dir / "failures.log"
        assert not log_path.exists()

    def test_alert_failure_appends(self):
        """Multiple failures should append to the log."""
        self.alert_manager.alert_failure(ValueError("Error 1"))
        self.alert_manager.alert_failure(ValueError("Error 2"))
        
        log_path = self.temp_log_dir / "failures.log"
        content = log_path.read_text(encoding="utf-8")
        
        assert content.count("FAILURE (ValueError)") == 2
        assert "Error 1" in content
        assert "Error 2" in content
