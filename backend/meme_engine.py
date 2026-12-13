"""Meme classification, custom expression matching, and temporal smoothing for Meme Tracker."""

import math
from dataclasses import dataclass
from typing import Any


BUILTIN_MEMES: dict[str, dict[str, str]] = {
    "absolute_cinema": {
        "id": "absolute_cinema",
        "label": "Absolute Cinema",
        "type": "image",
        "src": "memes/Absolute Cinema.png",
        "hint": "2 hands visible + both wrists raised above shoulders",
    },
    "laughing_cat": {
        "id": "laughing_cat",
        "label": "Laughing Cat",
        "type": "image",
        "src": "memes/Laughing Cat.png",
        "hint": "1 hand visible + wide open laughing mouth",
    },
    "panda_pointing": {
        "id": "panda_pointing",
        "label": "Panda Pointing",
        "type": "image",
        "src": "memes/Panda Pointing at Yourself.png",
        "hint": "1 hand visible + raised inner eyebrows",
    },
    "the_bird": {
        "id": "the_bird",
        "label": "The Bird",
        "type": "emoji",
        "text": "🖕",
        "hint": "1 hand visible + middle finger raised",
    },
    "happy_bunny": {
        "id": "happy_bunny",
        "label": "Happy Bunny",
        "type": "image",
        "src": "memes/Happy.png",
        "hint": "Big full smile on both sides",
    },
    "son": {
        "id": "son",
        "label": "Son",
        "type": "image",
        "src": "memes/Son.png",
        "hint": "Squinted eyes + brows down + pressed lips",
    },
    "thai_lung": {
        "id": "thai_lung",
        "label": "Thai Lung Monitor",
        "type": "image",
        "src": "memes/Thai Lung Monitor.png",
        "hint": "Wide jaw drop + puckered lips",
    },
    "minion_dark": {
        "id": "minion_dark",
        "label": "Minion In Dark",
        "type": "image",
        "src": "memes/Minion In Dark.png",
        "hint": "Lips pressed inward",
    },
    "the_rock": {
        "id": "the_rock",
        "label": "The Rock",
        "type": "image",
        "src": "memes/TheRock.png",
        "hint": "Right eyebrow raised + left eyebrow lowered",
    },
    "doakes": {
        "id": "doakes",
        "label": "Doakes Stalking",
        "type": "image",
        "src": "memes/Doakes Stalking.png",
        "hint": "Both eyebrows furrowed down heavily",
    },
    "thousand_yard_stare": {
        "id": "thousand_yard_stare",
        "label": "1000 Yard Stare",
        "type": "image",
        "src": "memes/1000 Yard Stare.png",
        "hint": "Blank neutral expression with wide-open eyes",
    },
}

# Keep alias for compatibility
MEMES = BUILTIN_MEMES


def _dist2d(a: dict[str, float], b: dict[str, float]) -> float:
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])


def extract_finger_pattern(points: list[dict[str, float]]) -> list[bool] | None:
    """Return [thumb, index, middle, ring, pinky] extension booleans independent of hand rotation."""
    if len(points) <= 20:
        return None
    wrist = points[0]
    palm_scale = max(1e-4, _dist2d(wrist, points[9]))
    # Thumb: compare tip (4) vs IP (3) distance to pinky MCP (17)
    thumb_open = _dist2d(points[4], points[17]) > _dist2d(points[3], points[17]) + 0.18 * palm_scale
    fingers = [thumb_open]
    for tip, pip in ((8, 6), (12, 10), (16, 14), (20, 18)):
        fingers.append(_dist2d(points[tip], wrist) > _dist2d(points[pip], wrist) + 0.12 * palm_scale)
    return fingers


def _is_middle_finger(points: list[dict[str, float]]) -> bool:
    pattern = extract_finger_pattern(points)
    if pattern is None:
        return False
    return (not pattern[1]) and pattern[2] and (not pattern[3]) and (not pattern[4])


def arms_are_up(pose: list[dict[str, float]]) -> bool:
    """Return True when both wrists are positioned higher on screen than both shoulders."""
    return len(pose) > 16 and pose[15]["y"] < pose[11]["y"] and pose[16]["y"] < pose[12]["y"]


def score_face_match(live_face: dict[str, float], target_face: dict[str, float]) -> float:
    """Return a [0.0, 1.0] similarity score designed to resist false matches while talking."""
    if not live_face or not target_face:
        return 0.0

    keys = sorted(set(target_face.keys()) | set(live_face.keys()))
    active_keys = [k for k in keys if target_face.get(k, 0.0) >= 0.20]

    if active_keys:
        weighted_diff = 0.0
        total_weight = 0.0
        for k in active_keys:
            t_val = target_face.get(k, 0.0)
            x_val = live_face.get(k, 0.0)
            weighted_diff += t_val * abs(x_val - t_val)
            total_weight += t_val
        active_score = 1.0 - (weighted_diff / max(total_weight, 1e-6))

        rest_keys = [k for k in keys if k not in active_keys]
        if rest_keys:
            rest_diffs = sorted((abs(live_face.get(k, 0.0) - target_face.get(k, 0.0)) for k in rest_keys), reverse=True)
            top_rest = rest_diffs[: min(6, len(rest_diffs))]
            rest_penalty = sum(top_rest) / len(top_rest)
        else:
            rest_penalty = 0.0

        return max(0.0, min(1.0, active_score - 0.55 * rest_penalty))

    # Neutral / subtle-expression profile: penalize top deviations (e.g. talking mouth movements)
    diffs = sorted((abs(live_face.get(k, 0.0) - target_face.get(k, 0.0)) for k in keys), reverse=True)
    top_diffs = diffs[: min(6, len(diffs))]
    mean_top = sum(top_diffs) / max(len(top_diffs), 1)
    return max(0.0, min(1.0, 1.0 - 2.2 * mean_top))


def evaluate_custom_rules(
    rules: list[dict[str, Any]],
    face: dict[str, float],
    hands: list[dict[str, Any]],
    pose: list[dict[str, float]],
) -> tuple[dict[str, str] | None, dict[str, float]]:
    """Score every custom rule and return (best_matching_meme, {rule_id: match_pct})."""
    scores: dict[str, float] = {}
    best_rule: dict[str, Any] | None = None
    best_margin = -1.0

    num_hands = len(hands)
    live_arms_up = arms_are_up(pose)
    live_patterns = [p for h in hands if (p := extract_finger_pattern(h.get("points", []))) is not None]

    for rule in rules:
        rid = str(rule.get("id", ""))
        if not rid:
            continue

        sig = rule.get("signature") or {}
        match_face = bool(rule.get("match_face", True))
        req_hands = str(rule.get("require_hands", "any"))
        req_arms_up = bool(rule.get("require_arms_up", False))
        req_hand_pose = str(rule.get("require_hand_pose", "any"))
        threshold = float(rule.get("accuracy", 78))

        gate_ok = True
        if req_hands in {"0", "1", "2"} and num_hands != int(req_hands):
            gate_ok = False
        if req_arms_up and not live_arms_up:
            gate_ok = False
        if gate_ok and req_hand_pose == "match":
            target_pattern = sig.get("hand_pattern")
            if target_pattern:
                if not any(pat == target_pattern for pat in live_patterns):
                    gate_ok = False
            elif num_hands == 0:
                gate_ok = False

        if not gate_ok:
            pct = 0.0
        elif match_face:
            target_face = sig.get("face_blendshapes") or {}
            pct = round(score_face_match(face, target_face) * 100.0, 1)
        else:
            pct = 100.0

        scores[rid] = pct

        if not rule.get("enabled", True):
            continue
        if gate_ok and pct >= threshold:
            margin = pct - threshold
            if best_rule is None or margin > best_margin:
                best_rule = rule
                best_margin = margin

    if best_rule is None:
        return None, scores

    meme_payload = {
        "id": str(best_rule["id"]),
        "label": str(best_rule.get("label", "Custom Meme")),
        "type": str(best_rule.get("type", "image")),
    }
    if meme_payload["type"] == "emoji":
        meme_payload["text"] = str(best_rule.get("text", "😎"))
    else:
        meme_payload["src"] = str(best_rule.get("src", ""))
    return meme_payload, scores


def _above_score(val: float, ref: float) -> float:
    """Map val >= ref to >= 75.0 (linearly up to 100.0) and val == 0 to 0.0."""
    if ref <= 0.0:
        return 100.0
    return max(0.0, min(100.0, (val / ref) * 75.0))


def _below_score(val: float, max_val: float) -> float:
    """Map val == 0 to 100.0, val == max_val to 75.0, and larger values toward 0.0."""
    if max_val <= 0.0:
        return 100.0 if val <= 0.0 else 0.0
    return max(0.0, min(100.0, 100.0 - 25.0 * (val / max_val)))


def score_builtin_preset(
    preset_id: str,
    face: dict[str, float],
    hands: list[dict[str, Any]],
    pose: list[dict[str, float]],
) -> float:
    """Return a [0.0, 100.0] match score for a built-in preset where 75.0 equals default threshold."""
    num_hands = len(hands)

    if preset_id == "absolute_cinema":
        if num_hands == 2 and arms_are_up(pose):
            return 100.0
        if num_hands == 2:
            return 45.0
        return 0.0

    if preset_id == "laughing_cat":
        if num_hands != 1 or not face:
            return 0.0
        return round(min(_above_score(face.get("mouthLowerDownLeft", 0.0), 0.50), _above_score(face.get("jawOpen", 0.0), 0.15)), 1)

    if preset_id == "panda_pointing":
        if num_hands != 1 or not face:
            return 0.0
        return round(_above_score(face.get("browInnerUp", 0.0), 0.20), 1)

    if preset_id == "the_bird":
        return 100.0 if (num_hands == 1 and _is_middle_finger(hands[0].get("points", []))) else 0.0

    if not face:
        return 0.0

    if preset_id == "happy_bunny":
        return round(min(_above_score(face.get("mouthSmileLeft", 0.0), 0.65), _above_score(face.get("mouthSmileRight", 0.0), 0.65)), 1)

    if preset_id == "son":
        pos = min(
            _above_score(face.get("eyeSquintRight", 0.0), 0.45),
            _above_score(face.get("eyeSquintLeft", 0.0), 0.35),
            _above_score(face.get("browDownLeft", 0.0), 0.25),
            max(
                _above_score(face.get("mouthPressRight", 0.0), 0.10),
                _above_score(face.get("mouthDimpleRight", 0.0), 0.10),
            ),
        )
        guard = min(
            _below_score(face.get("jawOpen", 0.0), 0.10),
            _below_score(face.get("mouthSmileRight", 0.0), 0.40),
        ) / 100.0
        return round(pos * guard, 1)

    if preset_id == "thai_lung":
        return round(min(_above_score(face.get("jawOpen", 0.0), 0.45), _above_score(face.get("mouthPucker", 0.0), 0.40)), 1)

    if preset_id == "minion_dark":
        return round(min(_above_score(face.get("mouthPressLeft", 0.0), 0.20), _above_score(face.get("mouthPressRight", 0.0), 0.20)), 1)

    if preset_id == "the_rock":
        return round(min(_above_score(face.get("browOuterUpRight", 0.0), 0.40), _above_score(face.get("browDownLeft", 0.0), 0.25)), 1)

    if preset_id == "doakes":
        pos = min(
            _above_score(face.get("browDownLeft", 0.0), 0.45),
            _above_score(face.get("browDownRight", 0.0), 0.40),
        )
        guard = _below_score(face.get("jawOpen", 0.0), 0.10) / 100.0
        return round(pos * guard, 1)

    if preset_id == "thousand_yard_stare":
        return round(
            min(
                _below_score(face.get("jawOpen", 0.0), 0.05),
                _below_score(face.get("mouthSmileLeft", 0.0), 0.10),
                _below_score(face.get("browDownLeft", 0.0), 0.10),
                _below_score(face.get("browInnerUp", 0.0), 0.10),
                _below_score(face.get("eyeBlinkLeft", 0.0), 0.10),
                _below_score(face.get("eyeBlinkRight", 0.0), 0.10),
            ),
            1,
        )

    return 0.0


def evaluate_builtin_presets(
    face: dict[str, float],
    hands: list[dict[str, Any]],
    pose: list[dict[str, float]],
    enabled_preset_ids: set[str] | None = None,
    preset_overrides: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, str] | None, dict[str, float]]:
    """Score all built-in presets (supporting per-preset accuracy & face calibration)."""
    overrides = preset_overrides or {}
    preset_scores: dict[str, float] = {}
    matched_preset: dict[str, str] | None = None

    for pid, preset in BUILTIN_MEMES.items():
        override = overrides.get(pid) or {}
        threshold = float(override.get("accuracy", 75))

        if override.get("signature"):
            custom_equivalent = {
                "id": pid,
                "label": preset["label"],
                "type": preset["type"],
                "src": preset.get("src", ""),
                "text": preset.get("text", ""),
                "accuracy": threshold,
                "match_face": bool(override.get("match_face", True)),
                "require_hands": str(override.get("require_hands", "any")),
                "require_arms_up": bool(override.get("require_arms_up", False)),
                "require_hand_pose": str(override.get("require_hand_pose", "any")),
                "enabled": True,
                "signature": override["signature"],
            }
            _, custom_scores = evaluate_custom_rules([custom_equivalent], face, hands, pose)
            pct = custom_scores.get(pid, 0.0)
        else:
            pct = score_builtin_preset(pid, face, hands, pose)

        preset_scores[pid] = pct

        allowed = enabled_preset_ids is None or pid in enabled_preset_ids
        if matched_preset is None and allowed and pct >= threshold:
            matched_preset = preset

    return matched_preset, preset_scores


def detect_meme(
    face: dict[str, float],
    hands: list[dict[str, Any]],
    pose: list[dict[str, float]],
    custom_rules: list[dict[str, Any]] | None = None,
    use_builtin_presets: bool = True,
    enabled_preset_ids: set[str] | None = None,
    preset_overrides: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, str] | None, dict[str, float], dict[str, float]]:
    """Evaluate custom trained rules first, then enabled built-in presets."""
    rule_scores: dict[str, float] = {}
    preset_scores: dict[str, float] = {}

    if custom_rules:
        matched, rule_scores = evaluate_custom_rules(custom_rules, face, hands, pose)
        if matched is not None:
            return matched, rule_scores, preset_scores

    matched_preset, preset_scores = evaluate_builtin_presets(
        face,
        hands,
        pose,
        enabled_preset_ids=enabled_preset_ids,
        preset_overrides=preset_overrides,
    )
    if use_builtin_presets and matched_preset is not None:
        return matched_preset, rule_scores, preset_scores

    return None, rule_scores, preset_scores


@dataclass
class MemeStabilizer:
    """Debounces meme transitions to prevent single-frame flickering."""

    hold_ms: int = 120
    release_ms: int = 220

    def __post_init__(self) -> None:
        self._active: dict[str, str] | None = None
        self._candidate_id: str | None = None
        self._candidate_since_ms: int = 0
        self._none_since_ms: int | None = None

    def configure(self, hold_ms: int | None = None, release_ms: int | None = None) -> None:
        if hold_ms is not None:
            self.hold_ms = max(0, int(hold_ms))
        if release_ms is not None:
            self.release_ms = max(0, int(release_ms))

    def update(self, raw_meme: dict[str, str] | None, timestamp_ms: int) -> dict[str, str] | None:
        raw_id = raw_meme["id"] if raw_meme else None
        active_id = self._active["id"] if self._active else None

        if raw_id == active_id:
            self._candidate_id = None
            self._none_since_ms = None
            return self._active

        if raw_meme is None:
            self._candidate_id = None
            if self._active is None:
                return None
            if self._none_since_ms is None:
                self._none_since_ms = timestamp_ms
            if timestamp_ms - self._none_since_ms >= self.release_ms:
                self._active = None
                self._none_since_ms = None
            return self._active

        self._none_since_ms = None
        if raw_id != self._candidate_id:
            self._candidate_id = raw_id
            self._candidate_since_ms = timestamp_ms

        if timestamp_ms - self._candidate_since_ms >= self.hold_ms:
            self._active = raw_meme
            self._candidate_id = None

        return self._active
