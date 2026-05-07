from pathlib import Path
from typing import Dict, List, Any
import re
import json

class EnvManager:
    """
    Utility class to manage .env file reading and writing.
    Preserves comments and structure where possible.
    Handles complex types (dict, list) as JSON strings.
    """
    def __init__(self, env_path: Path):
        self.env_path = env_path
        self.lines: List[str] = []
        self.key_line_map: Dict[str, int] = {}
        self._load()

    def _load(self):
        """Load the .env file into memory."""
        if not self.env_path.exists():
            self.lines = []
            return

        with open(self.env_path, 'r', encoding='utf-8') as f:
            self.lines = f.readlines()

        self._map_keys()

    def _map_keys(self):
        """Map keys to their line numbers for quick updates."""
        self.key_line_map = {}
        # improved regex to handle 'export KEY=VAL' or just 'KEY=VAL'
        key_pattern = re.compile(r'^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=')
        
        for idx, line in enumerate(self.lines):
            match = key_pattern.match(line)
            if match:
                key = match.group(1)
                self.key_line_map[key] = idx

    def get(self, key: str, default: Any = "") -> Any:
        """Get value. If default is list/dict, attempt to parse JSON from env string."""
        val_str = ""
        if key in self.key_line_map:
            line = self.lines[self.key_line_map[key]]
            parts = line.split('=', 1)
            if len(parts) == 2:
                val_str = parts[1].strip()
                # Remove inline comments mostly
                if "#" in val_str and not (val_str.startswith("'") or val_str.startswith('"') or val_str.startswith("{") or val_str.startswith("[")):
                     # Basic heater check for comments
                     val_parts = val_str.split(" #", 1)
                     if len(val_parts) > 1:
                         val_str = val_parts[0].strip()

        if isinstance(default, (dict, list)):
            try:
                # If valid JSON, return parsed
                if not val_str:
                    return default
                # Remove quotes if they wrap the JSON
                if (val_str.startswith("'") and val_str.endswith("'")) or (val_str.startswith('"') and val_str.endswith('"')):
                     val_str = val_str[1:-1]
                return json.loads(val_str)
            except json.JSONDecodeError:
                return default
        
        return val_str if val_str else default
    
    def set(self, key: str, value: Any):
        """Update or add a key-value pair. Serializes dict/list to JSON."""
        
        if isinstance(value, (dict, list)):
            str_val = json.dumps(value)
            # Escape for .env if needed? Usually single quotes work best for JSON in env
            # But let's just write raw string, pydantic handles it.
            # Ideally wrap in single quotes to avoid shell issues if loaded by shell
            str_val = f"'{str_val}'" 
        else:
            str_val = str(value)

        new_line = f"{key}={str_val}\n"
        
        if key in self.key_line_map:
            # Update existing line
            idx = self.key_line_map[key]
            current_line = self.lines[idx]
            comment_part = ""
            # Try to preserve comment
            if "#" in current_line:
                 # Very naive comment preservation
                 parts = current_line.split(" #", 1)
                 if len(parts) > 1:
                     comment_part = " #" + parts[1]
            
            if not comment_part and current_line.endswith("\n"):
                comment_part = ""
            elif not comment_part:
                comment_part = "\n"

            comment_part = comment_part.rstrip("\n") + "\n"
            self.lines[idx] = f"{key}={str_val}{comment_part}"
        else:
            # Add new key
            if self.lines and not self.lines[-1].endswith('\n'):
                self.lines[-1] += '\n'
            self.lines.append(new_line)
            self.key_line_map[key] = len(self.lines) - 1

    def save(self):
        """Write changes back to the .env file."""
        with open(self.env_path, 'w', encoding='utf-8') as f:
            f.writelines(self.lines)
