"""Virtual camera output and full-frame meme flash compositor for Meme Tracker."""

from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

try:
    import pyvirtualcam
except ImportError:  # pragma: no cover - optional fallback
    pyvirtualcam = None  # type: ignore[assignment]


OUTPUT_WIDTH = 1280
OUTPUT_HEIGHT = 720
FLASH_IN_MS = 140
FADE_OUT_MS = 250


def fit_cover_bgr(image: np.ndarray, width: int = OUTPUT_WIDTH, height: int = OUTPUT_HEIGHT) -> np.ndarray:
    """Resize and center-crop an image to fill width x height without distortion."""
    ih, iw = image.shape[:2]
    if iw == width and ih == height:
        return image
    scale = max(width / iw, height / ih)
    nw, nh = max(1, int(round(iw * scale))), max(1, int(round(ih * scale)))
    resized = cv2.resize(image, (nw, nh), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    x0 = max(0, (nw - width) // 2)
    y0 = max(0, (nh - height) // 2)
    return resized[y0 : y0 + height, x0 : x0 + width]


def resolve_meme_asset(src: str, frontend_dir: Path, user_memes_dir: Path | None = None) -> Path | None:
    """Resolve 'user-memes/<file>' or 'memes/<file>' safely to an existing file."""
    if src.startswith("user-memes/") and user_memes_dir is not None:
        candidate = (user_memes_dir / src.removeprefix("user-memes/")).resolve()
        if user_memes_dir.resolve() in candidate.parents and candidate.is_file():
            return candidate
    candidate = (frontend_dir / src).resolve()
    if frontend_dir.resolve() in candidate.parents and candidate.is_file():
        return candidate
    return None


def _render_meme_canvas(
    meme: dict[str, str],
    frontend_dir: Path,
    user_memes_dir: Path | None = None,
) -> np.ndarray:
    """Pre-render a 1280x720 BGR frame for an image or emoji meme."""
    if meme.get("type") == "image" and meme.get("src"):
        img_path = resolve_meme_asset(meme["src"], frontend_dir, user_memes_dir)
        raw = cv2.imread(str(img_path), cv2.IMREAD_UNCHANGED) if img_path is not None else None
        if raw is not None:
            if raw.ndim == 2:
                raw = cv2.cvtColor(raw, cv2.COLOR_GRAY2BGR)
            elif raw.shape[2] == 4:
                bgr = raw[:, :, :3]
                alpha = raw[:, :, 3:4].astype(np.float32) / 255.0
                bg = np.full_like(bgr, 15, dtype=np.float32)
                raw = (bgr.astype(np.float32) * alpha + bg * (1.0 - alpha)).astype(np.uint8)

            backdrop = fit_cover_bgr(raw, OUTPUT_WIDTH, OUTPUT_HEIGHT)
            backdrop = cv2.GaussianBlur(backdrop, (51, 51), 0)
            backdrop = (backdrop.astype(np.float32) * 0.35).astype(np.uint8)

            ih, iw = raw.shape[:2]
            scale = min((OUTPUT_WIDTH * 0.92) / iw, (OUTPUT_HEIGHT * 0.92) / ih)
            fw, fh = max(1, int(round(iw * scale))), max(1, int(round(ih * scale)))
            fg = cv2.resize(raw, (fw, fh), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
            x0 = (OUTPUT_WIDTH - fw) // 2
            y0 = (OUTPUT_HEIGHT - fh) // 2
            backdrop[y0 : y0 + fh, x0 : x0 + fw] = fg
            return backdrop

    canvas = Image.new("RGBA", (OUTPUT_WIDTH, OUTPUT_HEIGHT), (15, 23, 42, 255))
    draw = ImageDraw.Draw(canvas)
    text = meme.get("text", meme.get("label", "MEME"))
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Apple Color Emoji.ttc", 160)
        emoji_layer = Image.new("RGBA", (720, 280), (0, 0, 0, 0))
        ImageDraw.Draw(emoji_layer).text((40, 40), text, font=font, embedded_color=True)
        bbox = emoji_layer.getbbox()
        if bbox:
            emoji_layer = emoji_layer.crop(bbox)
        ew, eh = emoji_layer.size
        scale = min(920 / max(ew, 1), 460 / max(eh, 1))
        nw, nh = max(1, int(round(ew * scale))), max(1, int(round(eh * scale)))
        emoji_layer = emoji_layer.resize((nw, nh), Image.Resampling.LANCZOS)
        canvas.alpha_composite(
            emoji_layer,
            ((OUTPUT_WIDTH - nw) // 2, (OUTPUT_HEIGHT - nh) // 2),
        )
    except OSError:
        draw.text((OUTPUT_WIDTH // 2 - 80, OUTPUT_HEIGHT // 2 - 20), meme.get("label", "MEME"), fill=(248, 250, 252, 255))

    rgb = np.array(canvas.convert("RGB"))
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


class MemeFlashCompositor:
    """Composites normal webcam video with full-frame meme flash transitions."""

    def __init__(
        self,
        memes: dict[str, dict[str, str]],
        frontend_dir: Path,
        user_memes_dir: Path | None = None,
    ) -> None:
        self.frontend_dir = frontend_dir
        self.user_memes_dir = user_memes_dir
        self.canvases: dict[str, np.ndarray] = {}
        self.sync_memes(list(memes.values()))
        self.white_frame = np.full((OUTPUT_HEIGHT, OUTPUT_WIDTH, 3), 255, dtype=np.uint8)

        self.enabled: bool = True
        self.flash_mode: str = "pulse"  # "pulse" or "hold"
        self.flash_duration_ms: int = 1200

        self._last_seen_id: str | None = None
        self._showing_id: str | None = None
        self._trigger_ts: int = 0
        self._fade_start_ts: int | None = None
        self._fade_from_id: str | None = None

    def sync_memes(self, meme_list: list[dict[str, Any]]) -> None:
        """Ensure pre-rendered canvases exist for all active built-in and custom memes."""
        for meme in meme_list:
            mid = str(meme.get("id", ""))
            if not mid:
                continue
            if mid not in self.canvases:
                self.canvases[mid] = _render_meme_canvas(meme, self.frontend_dir, self.user_memes_dir)

    def upsert_meme(self, meme: dict[str, Any]) -> None:
        mid = str(meme.get("id", ""))
        if mid:
            self.canvases[mid] = _render_meme_canvas(meme, self.frontend_dir, self.user_memes_dir)

    def remove_meme(self, meme_id: str) -> None:
        self.canvases.pop(meme_id, None)
        if self._showing_id == meme_id:
            self._showing_id = None
        if self._fade_from_id == meme_id:
            self._fade_from_id = None

    def configure(
        self,
        *,
        enabled: bool | None = None,
        flash_mode: str | None = None,
        flash_duration_ms: int | None = None,
    ) -> None:
        if enabled is not None:
            self.enabled = bool(enabled)
        if flash_mode in {"pulse", "hold"}:
            self.flash_mode = flash_mode
        if flash_duration_ms is not None:
            self.flash_duration_ms = max(300, min(5000, int(flash_duration_ms)))

    def snapshot_config(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "flash_mode": self.flash_mode,
            "flash_duration_ms": self.flash_duration_ms,
        }

    def compose(self, webcam_bgr: np.ndarray, active_meme: dict[str, str] | None, timestamp_ms: int) -> np.ndarray:
        webcam_canvas = fit_cover_bgr(webcam_bgr, OUTPUT_WIDTH, OUTPUT_HEIGHT)
        if not self.enabled:
            self._showing_id = None
            self._fade_start_ts = None
            self._last_seen_id = active_meme["id"] if active_meme else None
            return webcam_canvas

        meme_id = active_meme["id"] if active_meme else None

        if meme_id != self._last_seen_id:
            self._last_seen_id = meme_id
            if meme_id is not None:
                if meme_id not in self.canvases and active_meme is not None:
                    self.upsert_meme(active_meme)
                if meme_id in self.canvases:
                    self._showing_id = meme_id
                    self._trigger_ts = timestamp_ms
                    self._fade_start_ts = None
                    self._fade_from_id = None
            elif self.flash_mode == "hold" and self._showing_id is not None:
                self._fade_from_id = self._showing_id
                self._showing_id = None
                self._fade_start_ts = timestamp_ms

        if self._showing_id is not None and self.flash_mode == "pulse":
            expire_ts = self._trigger_ts + self.flash_duration_ms
            if timestamp_ms >= expire_ts:
                self._fade_from_id = self._showing_id
                self._showing_id = None
                self._fade_start_ts = expire_ts

        if self._showing_id is not None and self._showing_id in self.canvases:
            meme_frame = self.canvases[self._showing_id]
            elapsed = max(0, timestamp_ms - self._trigger_ts)
            if elapsed < FLASH_IN_MS:
                flash_alpha = 0.65 * (1.0 - (elapsed / FLASH_IN_MS))
                return cv2.addWeighted(self.white_frame, flash_alpha, meme_frame, 1.0 - flash_alpha, 0.0)
            return meme_frame

        if self._fade_start_ts is not None and self._fade_from_id in self.canvases:
            fade_elapsed = max(0, timestamp_ms - self._fade_start_ts)
            if fade_elapsed < FADE_OUT_MS:
                meme_alpha = 1.0 - (fade_elapsed / FADE_OUT_MS)
                return cv2.addWeighted(
                    self.canvases[self._fade_from_id], meme_alpha, webcam_canvas, 1.0 - meme_alpha, 0.0
                )
            self._fade_start_ts = None
            self._fade_from_id = None

        return webcam_canvas


class VirtualCameraOutput:
    """Safe wrapper around pyvirtualcam for OBS Virtual Camera output."""

    def __init__(self, width: int = OUTPUT_WIDTH, height: int = OUTPUT_HEIGHT, fps: int = 30) -> None:
        self.width = width
        self.height = height
        self.fps = fps
        self.cam: Any = None
        self.device_name: str | None = None
        self.error: str | None = None

    def start(self) -> bool:
        if pyvirtualcam is None:
            self.error = "pyvirtualcam is not installed"
            return False
        try:
            self.cam = pyvirtualcam.Camera(
                width=self.width,
                height=self.height,
                fps=self.fps,
                fmt=pyvirtualcam.PixelFormat.BGR,
            )
            self.device_name = str(self.cam.device)
            self.error = None
            return True
        except Exception as exc:  # noqa: BLE001
            self.cam = None
            self.device_name = None
            self.error = str(exc)
            return False

    def send(self, frame_bgr: np.ndarray) -> None:
        if self.cam is not None:
            self.cam.send(frame_bgr)

    def close(self) -> None:
        if self.cam is not None:
            try:
                self.cam.close()
            finally:
                self.cam = None
