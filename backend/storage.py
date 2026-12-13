"""Self-contained user data storage for Meme Tracker (memes, trained rules, settings)."""

import base64
import json
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Any


def default_data_dir() -> Path:
    """Return the OS-standard application support directory for Meme Tracker."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "MemeTracker"
    if sys.platform.startswith("win"):
        appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(appdata) / "MemeTracker"
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / "MemeTracker"


DEFAULT_SETTINGS: dict[str, Any] = {
    "hold_ms": 120,
    "release_ms": 220,
    "use_builtin_presets": True,
    "disabled_presets": [],
    "preset_overrides": {},
    "virtual_cam_enabled": True,
    "flash_mode": "pulse",
    "flash_duration_ms": 1200,
}


class TrackerStorage:
    """Manages persistent memes, expression rules, and user settings on disk."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = (data_dir or default_data_dir()).expanduser().resolve()
        self.memes_dir = self.data_dir / "memes"
        self.rules_path = self.data_dir / "rules.json"
        self.settings_path = self.data_dir / "settings.json"
        self.ensure_layout()

    def ensure_layout(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.memes_dir.mkdir(parents=True, exist_ok=True)
        if not self.rules_path.exists():
            self._write_json(self.rules_path, [])
        if not self.settings_path.exists():
            self._write_json(self.settings_path, dict(DEFAULT_SETTINGS))

    @staticmethod
    def _write_json(path: Path, payload: Any) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(path)

    def load_settings(self) -> dict[str, Any]:
        merged = dict(DEFAULT_SETTINGS)
        try:
            loaded = json.loads(self.settings_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                merged.update(loaded)
        except (OSError, json.JSONDecodeError):
            pass
        return merged

    def save_settings(self, settings: dict[str, Any]) -> dict[str, Any]:
        merged = dict(DEFAULT_SETTINGS)
        merged.update(settings)
        self._write_json(self.settings_path, merged)
        return merged

    def load_rules(self) -> list[dict[str, Any]]:
        try:
            loaded = json.loads(self.rules_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                return loaded
        except (OSError, json.JSONDecodeError):
            pass
        return []

    def save_rules(self, rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
        self._write_json(self.rules_path, rules)
        return rules

    def save_uploaded_image(self, data_url: str, filename: str) -> str:
        """Decode a base64 data URL image into memes_dir and return its relative URL 'user-memes/...'."""
        if "," not in data_url or not data_url.startswith("data:"):
            raise ValueError("Invalid image data URL")
        header, b64_data = data_url.split(",", 1)
        ext = Path(filename or "meme.png").suffix.lower()
        if ext not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
            if "png" in header:
                ext = ".png"
            elif "webp" in header:
                ext = ".webp"
            elif "gif" in header:
                ext = ".gif"
            else:
                ext = ".jpg"

        stem = re.sub(r"[^a-zA-Z0-9_-]+", "-", Path(filename or "meme").stem).strip("-") or "meme"
        unique_name = f"{stem[:32]}-{uuid.uuid4().hex[:8]}{ext}"
        target = self.memes_dir / unique_name
        target.write_bytes(base64.b64decode(b64_data))
        return f"user-memes/{unique_name}"

    def delete_user_image(self, src: str) -> None:
        if not src.startswith("user-memes/"):
            return
        rel = src.removeprefix("user-memes/")
        target = (self.memes_dir / rel).resolve()
        if target.parent == self.memes_dir.resolve() and target.is_file():
            target.unlink(missing_ok=True)
