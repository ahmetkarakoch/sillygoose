"""Unified MediaPipe tracker + HTTP/WebSocket server for Meme Tracker."""

import argparse
import asyncio
import json
import mimetypes
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections import Counter
from http import HTTPStatus
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import cv2
import mediapipe as mp
import websockets
from websockets.datastructures import Headers
from websockets.http11 import Request, Response

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BACKEND_DIR.parent
MODELS_DIR = BACKEND_DIR / "models"
FRONTEND_DIR = PROJECT_DIR / "frontend"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from meme_engine import (  # noqa: E402
    BUILTIN_MEMES,
    MemeStabilizer,
    arms_are_up,
    detect_meme,
    evaluate_custom_rules,
    extract_finger_pattern,
)
from storage import TrackerStorage  # noqa: E402
from virtual_cam import MemeFlashCompositor, VirtualCameraOutput  # noqa: E402


DEFAULT_PORT = 18420


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Meme Tracker Engine")
    parser.add_argument("--host", default="127.0.0.1", help="Server bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"HTTP + WebSocket port (default: {DEFAULT_PORT})")
    parser.add_argument(
        "--data-dir",
        default=None,
        help="User data directory for uploaded memes, rules, and settings",
    )
    parser.add_argument(
        "--camera",
        default="auto",
        help="Camera index (0, 1, ...) or 'auto' to skip virtual cameras (default: auto)",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=640,
        help="Max inference frame width in pixels for faster CPU tracking (default: 640)",
    )
    parser.add_argument("--hold-ms", type=int, default=None, help="Debounce hold time in ms")
    parser.add_argument("--release-ms", type=int, default=None, help="Debounce release time in ms")
    parser.add_argument("--no-virtual-cam", action="store_true", help="Disable OBS Virtual Camera output")
    parser.add_argument("--preview", action="store_true", help="Show the OpenCV debug preview window")
    return parser.parse_args()


def list_cameras() -> list[dict[str, Any]]:
    """Enumerate available cameras on macOS via system_profiler."""
    if sys.platform == "darwin":
        try:
            proc = subprocess.run(
                ["system_profiler", "-json", "SPCameraDataType"],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=True,
            )
            data = json.loads(proc.stdout)
            entries = data.get("SPCameraDataType", [])
            cameras = []
            for idx, entry in enumerate(entries):
                name = entry.get("_name", f"Camera {idx}")
                model_id = entry.get("spcamera_model-id", "")
                is_virtual = "virtual" in name.lower() or "obs" in model_id.lower()
                cameras.append({"index": idx, "name": name, "virtual": is_virtual})
            return cameras
        except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
            pass

    return [{"index": 0, "name": "Default Camera", "virtual": False}]


def select_default_camera(cameras: list[dict[str, Any]], requested: str) -> int:
    """Pick the requested camera index, or auto-select the first physical camera."""
    if requested != "auto":
        try:
            return int(requested)
        except ValueError:
            pass

    for cam in cameras:
        if not cam.get("virtual"):
            return int(cam["index"])
    return int(cameras[0]["index"]) if cameras else 0


def open_capture(index: int) -> cv2.VideoCapture:
    """Open an OpenCV VideoCapture using AVFoundation on macOS."""
    if sys.platform == "darwin":
        cap = cv2.VideoCapture(index, cv2.CAP_AVFOUNDATION)
        if cap.isOpened():
            return cap
        cap.release()
    return cv2.VideoCapture(index)


def extract_landmarks(landmarks: Any) -> list[dict[str, float]]:
    return [{"x": round(lm.x, 4), "y": round(lm.y, 4), "z": round(lm.z, 4)} for lm in landmarks]


def build_static_handler(frontend_root: Path, user_memes_root: Path):
    """Serve frontend assets and user-uploaded memes while passing WebSocket upgrades."""
    resolved_frontend = frontend_root.resolve()
    resolved_user_memes = user_memes_root.resolve()
    mimetypes.add_type("application/javascript", ".js")
    mimetypes.add_type("text/css", ".css")
    mimetypes.add_type("image/webp", ".webp")

    def process_request(_connection: Any, request: Request) -> Response | None:
        if request.headers.get("Upgrade", "").lower() == "websocket":
            return None

        raw_path = request.path.split("?", 1)[0]
        rel_path = unquote(raw_path).lstrip("/") or "index.html"

        if rel_path.startswith("user-memes/"):
            sub_path = rel_path.removeprefix("user-memes/")
            root_dir = resolved_user_memes
            target = (resolved_user_memes / sub_path).resolve()
        else:
            root_dir = resolved_frontend
            target = (resolved_frontend / rel_path).resolve()

        if target != root_dir and root_dir not in target.parents:
            return Response(HTTPStatus.FORBIDDEN, "Forbidden", Headers(), b"Forbidden\n")

        if target.is_dir():
            target = target / "index.html"

        if not target.is_file():
            return Response(HTTPStatus.NOT_FOUND, "Not Found", Headers(), b"Not Found\n")

        content_type, _ = mimetypes.guess_type(str(target))
        content_type = content_type or "application/octet-stream"
        headers = Headers(
            [
                ("Content-Type", content_type),
                ("Cache-Control", "no-cache" if target.suffix in {".html", ".js", ".css"} else "public, max-age=3600"),
            ]
        )
        body = b"" if request.method == "HEAD" else target.read_bytes()
        headers["Content-Length"] = str(len(body))
        return Response(HTTPStatus.OK, "OK", headers, body)

    return process_request


PRESET_CALIBRATION_GATES: dict[str, dict[str, Any]] = {
    "absolute_cinema": {"match_face": False, "require_hands": "2", "require_arms_up": True, "require_hand_pose": "any"},
    "laughing_cat": {"match_face": True, "require_hands": "1", "require_arms_up": False, "require_hand_pose": "any"},
    "panda_pointing": {"match_face": True, "require_hands": "1", "require_arms_up": False, "require_hand_pose": "any"},
    "the_bird": {"match_face": False, "require_hands": "1", "require_arms_up": False, "require_hand_pose": "match"},
}


class ExpressionCaptureSession:
    """Accumulates N live tracking frames and produces an averaged expression signature."""

    def __init__(self) -> None:
        self.active = False
        self.total_frames = 12
        self.samples: list[dict[str, Any]] = []
        self.result: dict[str, Any] | None = None
        self.capture_id: str | None = None
        self.target: dict[str, str] | None = None

    def start(self, frames: int = 12, target: dict[str, str] | None = None) -> None:
        self.active = True
        self.total_frames = max(3, min(30, int(frames)))
        self.samples = []
        self.result = None
        self.capture_id = uuid.uuid4().hex[:8]
        self.target = target

    def add_sample(self, face: dict[str, float], hands: list[dict[str, Any]], pose: list[dict[str, float]]) -> dict[str, Any] | None:
        if not self.active:
            return None
        patterns = [p for h in hands if (p := extract_finger_pattern(h.get("points", []))) is not None]
        self.samples.append(
            {
                "face": face,
                "hand_count": len(hands),
                "arms_up": arms_are_up(pose),
                "hand_pattern": tuple(patterns[0]) if patterns else None,
            }
        )
        if len(self.samples) >= self.total_frames:
            self.active = False
            self.result = self._finalize()
            return self.result
        return None

    def _finalize(self) -> dict[str, Any]:
        face_samples = [s["face"] for s in self.samples if s["face"]]
        avg_face: dict[str, float] = {}
        if face_samples:
            keys = face_samples[0].keys()
            for k in keys:
                avg_face[k] = round(sum(fs.get(k, 0.0) for fs in face_samples) / len(face_samples), 4)

        hand_counts = Counter(s["hand_count"] for s in self.samples)
        dominant_hands = hand_counts.most_common(1)[0][0] if hand_counts else 0

        arms_up_votes = sum(1 for s in self.samples if s["arms_up"])
        arms_up_flag = arms_up_votes > (len(self.samples) / 2)

        pattern_samples = [s["hand_pattern"] for s in self.samples if s["hand_pattern"] is not None]
        dominant_pattern = None
        if pattern_samples:
            dominant_pattern = list(Counter(pattern_samples).most_common(1)[0][0])

        return {
            "capture_id": self.capture_id,
            "face_blendshapes": avg_face,
            "hand_count": dominant_hands,
            "arms_up": arms_up_flag,
            "hand_pattern": dominant_pattern,
            "face_detected": bool(avg_face),
        }

    def snapshot(self) -> dict[str, Any]:
        return {
            "active": self.active,
            "progress": len(self.samples),
            "total": self.total_frames,
            "result": self.result,
            "target": self.target,
        }


class TrackerServer:
    """Coordinates MediaPipe inference, rule storage, and unified HTTP/WebSocket serving."""

    def __init__(
        self,
        args: argparse.Namespace,
        cameras: list[dict[str, Any]],
        initial_cam: int,
        storage: TrackerStorage,
    ) -> None:
        self.args = args
        self.storage = storage
        self.settings = storage.load_settings()
        if args.hold_ms is not None:
            self.settings["hold_ms"] = args.hold_ms
        if args.release_ms is not None:
            self.settings["release_ms"] = args.release_ms

        self.rules: list[dict[str, Any]] = storage.load_rules()
        self.cameras = cameras
        self.desired_camera_index = initial_cam
        self.stabilizer = MemeStabilizer(
            hold_ms=int(self.settings["hold_ms"]),
            release_ms=int(self.settings["release_ms"]),
        )
        self.compositor = MemeFlashCompositor(BUILTIN_MEMES, FRONTEND_DIR, storage.memes_dir)
        self.compositor.sync_memes(self.rules)
        self.compositor.configure(
            enabled=self.settings["virtual_cam_enabled"],
            flash_mode=self.settings["flash_mode"],
            flash_duration_ms=self.settings["flash_duration_ms"],
        )
        self.capture = ExpressionCaptureSession()
        self.preview_options: dict[str, Any] = {
            "match_face": True,
            "require_hands": "any",
            "require_arms_up": False,
            "require_hand_pose": "any",
        }

        self.state_lock = threading.Lock()
        self.latest_json: str = json.dumps(
            {
                "face_blendshapes": {},
                "hands": [],
                "pose": [],
                "active_meme": None,
                "rules": self.rules,
                "builtin_presets": self._builtin_presets_payload(),
                "rule_scores": {},
                "preset_scores": {},
                "capture": self.capture.snapshot(),
                "config": {
                    "hold_ms": self.stabilizer.hold_ms,
                    "release_ms": self.stabilizer.release_ms,
                    "use_builtin_presets": bool(self.settings.get("use_builtin_presets", True)),
                },
                "virtual_cam": {"available": False, "device": None, "error": None, **self.compositor.snapshot_config()},
                "camera": {"index": initial_cam, "name": "", "status": "initializing", "error": None},
                "cameras": cameras,
                "data_dir": str(storage.data_dir),
                "fps": 0,
                "t": 0,
            }
        )
        self.stop_event = threading.Event()
        self.clients: set[Any] = set()
        self.ws_loop = asyncio.new_event_loop()
        self.frame_event: asyncio.Event | None = None
        self.server_ready = threading.Event()
        self.server_error: BaseException | None = None

    def start_server_thread(self) -> threading.Thread:
        thread = threading.Thread(target=self._run_loop, daemon=True)
        thread.start()
        self.server_ready.wait(timeout=5.0)
        if self.server_error is not None:
            raise RuntimeError(f"Failed to start server on port {self.args.port}: {self.server_error}")
        return thread

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self.ws_loop)
        try:
            self.ws_loop.run_until_complete(self._serve())
        except BaseException as exc:  # noqa: BLE001
            self.server_error = exc
            self.server_ready.set()

    async def _serve(self) -> None:
        self.frame_event = asyncio.Event()
        process_request = build_static_handler(FRONTEND_DIR, self.storage.memes_dir)
        try:
            async with websockets.serve(
                self._ws_handler,
                self.args.host,
                self.args.port,
                process_request=process_request,
                max_size=16 * 1024 * 1024,
            ):
                self.server_ready.set()
                broadcaster_task = asyncio.create_task(self._broadcaster())
                try:
                    while not self.stop_event.is_set():
                        await asyncio.sleep(0.1)
                finally:
                    broadcaster_task.cancel()
        except OSError as exc:
            self.server_error = exc
            self.server_ready.set()

    async def _ws_handler(self, websocket: Any) -> None:
        self.clients.add(websocket)
        try:
            with self.state_lock:
                initial_payload = self.latest_json
            await websocket.send(initial_payload)

            async for raw_msg in websocket:
                try:
                    msg = json.loads(raw_msg)
                except json.JSONDecodeError:
                    continue
                self._handle_ws_message(msg)
        except websockets.exceptions.ConnectionClosed:
            pass
        finally:
            self.clients.discard(websocket)

    def _handle_ws_message(self, msg: dict[str, Any]) -> None:
        msg_type = msg.get("type")

        if msg_type == "config":
            with self.state_lock:
                self.stabilizer.configure(
                    hold_ms=msg.get("hold_ms"),
                    release_ms=msg.get("release_ms"),
                )
                self.settings["hold_ms"] = self.stabilizer.hold_ms
                self.settings["release_ms"] = self.stabilizer.release_ms
                if "use_builtin_presets" in msg:
                    self.settings["use_builtin_presets"] = bool(msg["use_builtin_presets"])
                self.storage.save_settings(self.settings)

        elif msg_type == "virtual_cam_config":
            with self.state_lock:
                self.compositor.configure(
                    enabled=msg.get("enabled"),
                    flash_mode=msg.get("flash_mode"),
                    flash_duration_ms=msg.get("flash_duration_ms"),
                )
                cfg = self.compositor.snapshot_config()
                self.settings["virtual_cam_enabled"] = cfg["enabled"]
                self.settings["flash_mode"] = cfg["flash_mode"]
                self.settings["flash_duration_ms"] = cfg["flash_duration_ms"]
                self.storage.save_settings(self.settings)

        elif msg_type == "toggle_preset":
            pid = str(msg.get("id", ""))
            if pid in BUILTIN_MEMES:
                with self.state_lock:
                    disabled = set(self.settings.get("disabled_presets") or [])
                    if msg.get("enabled", True):
                        disabled.discard(pid)
                    else:
                        disabled.add(pid)
                    self.settings["disabled_presets"] = sorted(disabled)
                    self.storage.save_settings(self.settings)

        elif msg_type == "set_all_presets":
            enabled = bool(msg.get("enabled", True))
            with self.state_lock:
                self.settings["use_builtin_presets"] = enabled
                if enabled:
                    self.settings["disabled_presets"] = []
                self.storage.save_settings(self.settings)

        elif msg_type == "update_preset":
            pid = str(msg.get("id", ""))
            if pid in BUILTIN_MEMES:
                with self.state_lock:
                    overrides = dict(self.settings.get("preset_overrides") or {})
                    entry = dict(overrides.get(pid) or {})
                    if "accuracy" in msg:
                        entry["accuracy"] = max(30, min(98, int(msg["accuracy"])))
                    if "signature" in msg and isinstance(msg["signature"], dict):
                        entry["signature"] = msg["signature"]
                        entry["match_face"] = bool(msg.get("match_face", True))
                        entry["require_hands"] = str(msg.get("require_hands", "any"))
                        entry["require_arms_up"] = bool(msg.get("require_arms_up", False))
                        entry["require_hand_pose"] = str(msg.get("require_hand_pose", "any"))
                    overrides[pid] = entry
                    self.settings["preset_overrides"] = overrides
                    self.storage.save_settings(self.settings)

        elif msg_type == "reset_preset":
            pid = str(msg.get("id", ""))
            if pid in BUILTIN_MEMES:
                with self.state_lock:
                    overrides = dict(self.settings.get("preset_overrides") or {})
                    overrides.pop(pid, None)
                    self.settings["preset_overrides"] = overrides
                    self.storage.save_settings(self.settings)

        elif msg_type == "select_camera" and "index" in msg:
            try:
                new_idx = int(msg["index"])
                with self.state_lock:
                    self.desired_camera_index = new_idx
            except (TypeError, ValueError):
                pass

        elif msg_type == "start_capture":
            target = msg.get("target")
            clean_target = None
            if isinstance(target, dict) and target.get("kind") in {"preset", "rule"} and target.get("id"):
                clean_target = {"kind": str(target["kind"]), "id": str(target["id"])}
            with self.state_lock:
                self.capture.start(frames=int(msg.get("frames", 12)), target=clean_target)

        elif msg_type == "preview_options":
            with self.state_lock:
                if "match_face" in msg:
                    self.preview_options["match_face"] = bool(msg["match_face"])
                if "require_hands" in msg:
                    self.preview_options["require_hands"] = str(msg["require_hands"])
                if "require_arms_up" in msg:
                    self.preview_options["require_arms_up"] = bool(msg["require_arms_up"])
                if "require_hand_pose" in msg:
                    self.preview_options["require_hand_pose"] = str(msg["require_hand_pose"])

        elif msg_type == "register_meme":
            self._register_meme(msg)

        elif msg_type == "update_rule":
            self._update_rule(msg)

        elif msg_type == "delete_rule":
            self._delete_rule(msg)

    def _builtin_presets_payload(self) -> list[dict[str, Any]]:
        disabled = set(self.settings.get("disabled_presets") or [])
        overrides = self.settings.get("preset_overrides") or {}
        result = []
        for preset in BUILTIN_MEMES.values():
            pid = preset["id"]
            ov = overrides.get(pid) or {}
            result.append(
                {
                    "id": pid,
                    "label": preset["label"],
                    "type": preset["type"],
                    "src": preset.get("src", ""),
                    "text": preset.get("text", ""),
                    "hint": preset.get("hint", ""),
                    "enabled": pid not in disabled,
                    "accuracy": int(ov.get("accuracy", 75)),
                    "calibrated": bool(ov.get("signature")),
                }
            )
        return result

    def _enabled_preset_ids(self) -> set[str]:
        disabled = set(self.settings.get("disabled_presets") or [])
        return {pid for pid in BUILTIN_MEMES if pid not in disabled}

    def apply_capture_target(self, target: dict[str, str], signature: dict[str, Any]) -> None:
        """Bind a completed capture session directly to a preset or custom rule."""
        tid = target.get("id", "")
        kind = target.get("kind", "")
        if kind == "preset" and tid in BUILTIN_MEMES:
            gates = PRESET_CALIBRATION_GATES.get(
                tid,
                {"match_face": True, "require_hands": "any", "require_arms_up": False, "require_hand_pose": "any"},
            )
            overrides = dict(self.settings.get("preset_overrides") or {})
            entry = dict(overrides.get(tid) or {})
            entry["signature"] = signature
            entry.update(gates)
            overrides[tid] = entry
            self.settings["preset_overrides"] = overrides
            self.storage.save_settings(self.settings)
        elif kind == "rule":
            for rule in self.rules:
                if rule.get("id") == tid:
                    rule["signature"] = signature
                    break
            self.storage.save_rules(self.rules)

    def _register_meme(self, msg: dict[str, Any]) -> None:
        label = str(msg.get("label", "")).strip() or "My Meme"
        meme_type = "emoji" if msg.get("meme_type") == "emoji" else "image"
        rule_id = f"custom_{uuid.uuid4().hex[:10]}"

        rule: dict[str, Any] = {
            "id": rule_id,
            "label": label,
            "type": meme_type,
            "accuracy": max(30, min(98, int(msg.get("accuracy", 78)))),
            "match_face": bool(msg.get("match_face", True)),
            "require_hands": str(msg.get("require_hands", "any")),
            "require_arms_up": bool(msg.get("require_arms_up", False)),
            "require_hand_pose": str(msg.get("require_hand_pose", "any")),
            "enabled": True,
            "signature": msg.get("signature") or {},
        }

        if meme_type == "emoji":
            rule["text"] = str(msg.get("emoji", "😎")).strip() or "😎"
        else:
            data_url = str(msg.get("image_data_url", ""))
            filename = str(msg.get("filename", "meme.png"))
            try:
                rule["src"] = self.storage.save_uploaded_image(data_url, filename)
            except (ValueError, OSError):
                return

        with self.state_lock:
            self.rules.append(rule)
            self.storage.save_rules(self.rules)
            self.compositor.upsert_meme(rule)

    def _update_rule(self, msg: dict[str, Any]) -> None:
        rid = str(msg.get("id", ""))
        if not rid:
            return
        with self.state_lock:
            for rule in self.rules:
                if rule.get("id") != rid:
                    continue
                if "label" in msg:
                    rule["label"] = str(msg["label"]).strip() or rule["label"]
                if "accuracy" in msg:
                    rule["accuracy"] = max(30, min(98, int(msg["accuracy"])))
                if "enabled" in msg:
                    rule["enabled"] = bool(msg["enabled"])
                if "match_face" in msg:
                    rule["match_face"] = bool(msg["match_face"])
                if "require_hands" in msg:
                    rule["require_hands"] = str(msg["require_hands"])
                if "require_arms_up" in msg:
                    rule["require_arms_up"] = bool(msg["require_arms_up"])
                if "require_hand_pose" in msg:
                    rule["require_hand_pose"] = str(msg["require_hand_pose"])
                if "signature" in msg and isinstance(msg["signature"], dict):
                    rule["signature"] = msg["signature"]
                break
            self.storage.save_rules(self.rules)

    def _delete_rule(self, msg: dict[str, Any]) -> None:
        rid = str(msg.get("id", ""))
        if not rid:
            return
        with self.state_lock:
            removed_src: str | None = None
            kept: list[dict[str, Any]] = []
            for rule in self.rules:
                if rule.get("id") == rid:
                    removed_src = rule.get("src")
                else:
                    kept.append(rule)
            self.rules = kept
            self.storage.save_rules(self.rules)
            self.compositor.remove_meme(rid)
            if removed_src and not any(r.get("src") == removed_src for r in self.rules):
                self.storage.delete_user_image(removed_src)

    async def _broadcaster(self) -> None:
        assert self.frame_event is not None
        while not self.stop_event.is_set():
            await self.frame_event.wait()
            self.frame_event.clear()
            if not self.clients:
                continue
            with self.state_lock:
                payload = self.latest_json
            websockets.broadcast(self.clients, payload)

    def publish(self, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload)
        with self.state_lock:
            self.latest_json = encoded
        if self.frame_event is not None and not self.ws_loop.is_closed():
            self.ws_loop.call_soon_threadsafe(self.frame_event.set)


def create_landmarkers():
    BaseOptions = mp.tasks.BaseOptions
    VisionRunningMode = mp.tasks.vision.RunningMode
    CPU = BaseOptions.Delegate.CPU

    face_landmarker = mp.tasks.vision.FaceLandmarker.create_from_options(
        mp.tasks.vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(MODELS_DIR / "face_landmarker.task"), delegate=CPU),
            running_mode=VisionRunningMode.VIDEO,
            output_face_blendshapes=True,
            num_faces=1,
        )
    )
    hand_landmarker = mp.tasks.vision.HandLandmarker.create_from_options(
        mp.tasks.vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(MODELS_DIR / "hand_landmarker.task"), delegate=CPU),
            running_mode=VisionRunningMode.VIDEO,
            num_hands=2,
        )
    )
    pose_landmarker = mp.tasks.vision.PoseLandmarker.create_from_options(
        mp.tasks.vision.PoseLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(MODELS_DIR / "pose_landmarker.task"), delegate=CPU),
            running_mode=VisionRunningMode.VIDEO,
        )
    )
    return face_landmarker, hand_landmarker, pose_landmarker


def camera_name_for(cameras: list[dict[str, Any]], index: int) -> str:
    for cam in cameras:
        if cam["index"] == index:
            return str(cam["name"])
    return f"Camera {index}"


def main() -> int:
    args = parse_args()
    data_dir = Path(args.data_dir) if args.data_dir else None
    storage = TrackerStorage(data_dir)
    cameras = list_cameras()
    active_cam_index = select_default_camera(cameras, str(args.camera))
    server = TrackerServer(args, cameras, active_cam_index, storage)

    def handle_signal(_signum: int, _frame: Any) -> None:
        server.stop_event.set()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    try:
        server.start_server_thread()
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        print(f"Check if another process is already using port {args.port}.")
        return 1

    face_landmarker, hand_landmarker, pose_landmarker = create_landmarkers()

    vcam = VirtualCameraOutput()
    vcam_ready = False if args.no_virtual_cam else vcam.start()
    if not args.no_virtual_cam:
        if vcam_ready:
            print(f"Virtual camera active:  {vcam.device_name}")
        else:
            print(f"Virtual camera inactive: {vcam.error}")

    base_url = f"http://{args.host}:{args.port}"
    print(f"Meme Tracker live at {base_url}/index.html")
    print(f"OBS Overlay URL:        {base_url}/overlay.html")
    print(f"User Data Folder:       {storage.data_dir}")
    print("Detected cameras:")
    for cam in cameras:
        tag = " [virtual]" if cam["virtual"] else ""
        marker = " <-- selected" if cam["index"] == active_cam_index else ""
        print(f"  [{cam['index']}] {cam['name']}{tag}{marker}")
    print("Press Ctrl+C in terminal" + (" or 'q' in preview window" if args.preview else "") + " to quit.\n")

    cap: cv2.VideoCapture | None = None
    prev_time = time.monotonic()
    last_timestamp_ms = 0
    consecutive_failures = 0

    try:
        while not server.stop_event.is_set():
            with server.state_lock:
                desired_idx = server.desired_camera_index
                rules_snapshot = list(server.rules)
                use_builtin = bool(server.settings.get("use_builtin_presets", True))
                presets_payload = server._builtin_presets_payload()
                vcam_cfg = server.compositor.snapshot_config()
                cfg = {
                    "hold_ms": server.stabilizer.hold_ms,
                    "release_ms": server.stabilizer.release_ms,
                    "use_builtin_presets": use_builtin,
                }

            if not cameras:
                err = "No cameras detected on this device. Connect or enable a webcam and restart the engine."
                server.publish(
                    {
                        "face_blendshapes": {},
                        "hands": [],
                        "pose": [],
                        "active_meme": None,
                        "rules": rules_snapshot,
                        "builtin_presets": presets_payload,
                        "rule_scores": {},
                        "preset_scores": {},
                        "capture": server.capture.snapshot(),
                        "config": cfg,
                        "virtual_cam": {
                            "available": vcam_ready,
                            "device": vcam.device_name,
                            "error": vcam.error,
                            **vcam_cfg,
                        },
                        "camera": {"index": -1, "name": "None", "status": "error", "error": err},
                        "cameras": [],
                        "data_dir": str(storage.data_dir),
                        "fps": 0,
                        "t": int(time.time() * 1000),
                    }
                )
                time.sleep(2.0)
                cameras = list_cameras()
                if cameras:
                    active_cam_index = select_default_camera(cameras, str(args.camera))
                    with server.state_lock:
                        server.cameras = cameras
                        server.desired_camera_index = active_cam_index
                continue

            if cap is None or desired_idx != active_cam_index:
                if cap is not None:
                    cap.release()
                active_cam_index = desired_idx
                consecutive_failures = 0
                cam_name = camera_name_for(cameras, active_cam_index)
                print(f"\nOpening camera [{active_cam_index}] {cam_name}...")
                cap = open_capture(active_cam_index)
                if not cap.isOpened():
                    cap.release()
                    cap = None
                    err = (
                        f"Camera [{active_cam_index}] {cam_name} unavailable "
                        "(check macOS Camera permission or choose another camera)."
                    )
                    print(f"WARNING: {err}")
                    server.publish(
                        {
                            "face_blendshapes": {},
                            "hands": [],
                            "pose": [],
                            "active_meme": None,
                            "rules": rules_snapshot,
                            "builtin_presets": presets_payload,
                            "rule_scores": {},
                            "preset_scores": {},
                            "capture": server.capture.snapshot(),
                            "config": cfg,
                            "virtual_cam": {
                                "available": vcam_ready,
                                "device": vcam.device_name,
                                "error": vcam.error,
                                **vcam_cfg,
                            },
                            "camera": {"index": active_cam_index, "name": cam_name, "status": "error", "error": err},
                            "cameras": cameras,
                            "data_dir": str(storage.data_dir),
                            "fps": 0,
                            "t": int(time.time() * 1000),
                        }
                    )
                    time.sleep(1.5)
                    continue

            ret, frame = cap.read()
            if not ret or frame is None:
                consecutive_failures += 1
                if consecutive_failures == 1:
                    cam_name = camera_name_for(cameras, active_cam_index)
                    server.publish(
                        {
                            "face_blendshapes": {},
                            "hands": [],
                            "pose": [],
                            "active_meme": None,
                            "rules": rules_snapshot,
                            "builtin_presets": presets_payload,
                            "rule_scores": {},
                            "preset_scores": {},
                            "capture": server.capture.snapshot(),
                            "config": cfg,
                            "virtual_cam": {
                                "available": vcam_ready,
                                "device": vcam.device_name,
                                "error": vcam.error,
                                **vcam_cfg,
                            },
                            "camera": {
                                "index": active_cam_index,
                                "name": cam_name,
                                "status": "warming_up",
                                "error": "Waiting for camera frames...",
                            },
                            "cameras": cameras,
                            "data_dir": str(storage.data_dir),
                            "fps": 0,
                            "t": int(time.time() * 1000),
                        }
                    )
                if consecutive_failures >= 30:
                    print(f"\nCamera [{active_cam_index}] stopped returning frames; reopening...")
                    cap.release()
                    cap = None
                    time.sleep(0.5)
                else:
                    time.sleep(0.05)
                continue

            consecutive_failures = 0
            frame = cv2.flip(frame, 1)
            h, w, _ = frame.shape
            if args.width > 0 and w > args.width:
                scale = args.width / w
                infer_frame = cv2.resize(frame, (args.width, max(1, int(h * scale))))
            else:
                infer_frame = frame

            rgb_frame = cv2.cvtColor(infer_frame, cv2.COLOR_BGR2RGB)
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)

            timestamp_ms = max(last_timestamp_ms + 1, int(time.time() * 1000))
            last_timestamp_ms = timestamp_ms

            face_result = face_landmarker.detect_for_video(mp_image, timestamp_ms)
            hand_result = hand_landmarker.detect_for_video(mp_image, timestamp_ms)
            pose_result = pose_landmarker.detect_for_video(mp_image, timestamp_ms)

            blendshapes: dict[str, float] = {}
            if face_result.face_blendshapes:
                for category in face_result.face_blendshapes[0]:
                    name = category.category_name
                    if "Left" in name:
                        name = name.replace("Left", "Right")
                    elif "Right" in name:
                        name = name.replace("Right", "Left")
                    blendshapes[name] = round(category.score, 4)

            hands_data: list[dict[str, Any]] = []
            if hand_result.hand_landmarks:
                for i, hand_lms in enumerate(hand_result.hand_landmarks):
                    handedness = hand_result.handedness[i][0].category_name
                    if handedness == "Left":
                        handedness = "Right"
                    elif handedness == "Right":
                        handedness = "Left"
                    hands_data.append({"label": handedness, "points": extract_landmarks(hand_lms)})

            pose_data: list[dict[str, float]] = []
            if pose_result.pose_landmarks:
                pose_data = extract_landmarks(pose_result.pose_landmarks[0])

            with server.state_lock:
                completed_sig = server.capture.add_sample(blendshapes, hands_data, pose_data)
                if completed_sig is not None and server.capture.target is not None:
                    server.apply_capture_target(server.capture.target, completed_sig)
                capture_snap = server.capture.snapshot()
                preview_opts = dict(server.preview_options)
                rules_snapshot = list(server.rules)
                use_builtin = bool(server.settings.get("use_builtin_presets", True))
                enabled_preset_ids = server._enabled_preset_ids()
                preset_overrides = dict(server.settings.get("preset_overrides") or {})
                presets_payload = server._builtin_presets_payload()

            if capture_snap.get("result") is not None:
                draft_rule = {
                    "id": "_draft",
                    "label": "Draft",
                    "type": "emoji",
                    "text": "😎",
                    "accuracy": 0,
                    "enabled": True,
                    **preview_opts,
                    "signature": capture_snap["result"],
                }
                _, draft_scores = evaluate_custom_rules([draft_rule], blendshapes, hands_data, pose_data)
                capture_snap["preview_score"] = draft_scores.get("_draft", 0.0)
            else:
                capture_snap["preview_score"] = None

            raw_meme, rule_scores, preset_scores = detect_meme(
                blendshapes,
                hands_data,
                pose_data,
                custom_rules=rules_snapshot,
                use_builtin_presets=use_builtin,
                enabled_preset_ids=enabled_preset_ids,
                preset_overrides=preset_overrides,
            )

            with server.state_lock:
                active_meme = server.stabilizer.update(raw_meme, timestamp_ms)
                vcam_frame = server.compositor.compose(frame, active_meme, timestamp_ms)
                vcam_cfg = server.compositor.snapshot_config()
                cfg = {
                    "hold_ms": server.stabilizer.hold_ms,
                    "release_ms": server.stabilizer.release_ms,
                    "use_builtin_presets": use_builtin,
                }

            if vcam_ready:
                vcam.send(vcam_frame)

            curr_time = time.monotonic()
            fps = int(1.0 / max(curr_time - prev_time, 1e-6))
            prev_time = curr_time

            cam_name = camera_name_for(cameras, active_cam_index)
            server.publish(
                {
                    "face_blendshapes": blendshapes,
                    "hands": hands_data,
                    "pose": pose_data,
                    "active_meme": active_meme,
                    "rules": rules_snapshot,
                    "builtin_presets": presets_payload,
                    "rule_scores": rule_scores,
                    "preset_scores": preset_scores,
                    "capture": capture_snap,
                    "config": cfg,
                    "virtual_cam": {
                        "available": vcam_ready,
                        "device": vcam.device_name,
                        "error": vcam.error,
                        **vcam_cfg,
                    },
                    "camera": {"index": active_cam_index, "name": cam_name, "status": "active", "error": None},
                    "cameras": cameras,
                    "data_dir": str(storage.data_dir),
                    "fps": fps,
                    "t": timestamp_ms,
                }
            )

            meme_label = active_meme["label"] if active_meme else "None"
            sys.stdout.write(
                f"\rCam[{active_cam_index}] | FPS: {fps:02d} | Face: {'Yes' if blendshapes else 'No '} | "
                f"Hands: {len(hands_data)} | Pose: {'Yes' if pose_data else 'No '} | "
                f"Meme: {meme_label:<20}"
            )
            sys.stdout.flush()

            if args.preview:
                if face_result.face_landmarks:
                    nose = face_result.face_landmarks[0][1]
                    cv2.circle(frame, (int(nose.x * w), int(nose.y * h)), 4, (0, 255, 0), -1)
                cv2.putText(
                    frame,
                    f"Meme: {meme_label} ({fps} FPS)",
                    (16, 36),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.9,
                    (0, 255, 160),
                    2,
                )
                cv2.imshow("Meme Tracker - Preview", frame)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
    finally:
        print("\nShutting down Meme Tracker...")
        server.stop_event.set()
        vcam.close()
        face_landmarker.close()
        hand_landmarker.close()
        pose_landmarker.close()
        if cap is not None:
            cap.release()
        if args.preview:
            cv2.destroyAllWindows()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
