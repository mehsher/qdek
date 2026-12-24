"""4-edge-strip + 4-corner-button state machine for Qdek."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Optional


@dataclass
class EdgeStepEvent:
    edge: str            # "top" | "bottom" | "left" | "right"
    action: str          # action id from config
    direction: int       # -1 or +1
    steps: int           # discrete ticks emitted this update
    delta: float         # signed axis delta since last tick
    normalized_pos: float  # 0..1 position along active edge axis


@dataclass
class CornerButtonEvent:
    corner: str          # "top_left" | "top_right" | "bottom_left" | "bottom_right"
    action: str          # button action id from config


class EdgeControlEngine:
    """Maps live normalized touchpad contacts onto 4 edge slide strips and 4 corner buttons."""

    def __init__(
        self,
        get_config: Callable[[], dict[str, Any]],
        on_step: Callable[[EdgeStepEvent], None],
        on_button: Callable[[CornerButtonEvent], None],
    ) -> None:
        self._get_config = get_config
        self._on_step = on_step
        self._on_button = on_button

        self.armed: bool = False
        self.locked_contact_id: Optional[int] = None
        self.active_edge: Optional[str] = None
        self.active_corner: Optional[str] = None

        self._last_axis: float = 0.0
        self._last_x: float = 0.0
        self._last_y: float = 0.0
        self._accum: float = 0.0
        self._total_travel: float = 0.0
        self._touch_down_time: float = 0.0
        self._last_button_ts: float = 0.0
        self._last_pulse_ts: float = 0.0
        self._last_step_dir: int = 0
        self._last_step_edge: Optional[str] = None

    def set_armed(self, armed: bool) -> None:
        armed = bool(armed)
        if armed == self.armed:
            return
        self.armed = armed
        if not armed:
            self._release_lock(allow_button=False)

    def _release_lock(self, allow_button: bool = False) -> None:
        if allow_button and self.active_corner is not None:
            now = time.monotonic()
            dt = now - self._touch_down_time
            if dt <= 0.65 and self._total_travel < 0.065 and (now - self._last_button_ts) >= 0.22:
                cfg = self._get_config()
                cc = cfg["corners"].get(self.active_corner, {})
                action = cc.get("action", "none")
                if cc.get("enabled", False) and action != "none":
                    self._last_button_ts = now
                    self._last_pulse_ts = now
                    self._last_step_edge = self.active_corner
                    self._last_step_dir = 0
                    self._on_button(CornerButtonEvent(corner=self.active_corner, action=action))

        self.locked_contact_id = None
        self.active_edge = None
        self.active_corner = None
        self._accum = 0.0
        self._total_travel = 0.0

    def reset(self) -> None:
        self.armed = False
        self._release_lock(allow_button=False)

    @staticmethod
    def map_to_calibrated(x: float, y: float, bounds: dict[str, float]) -> tuple[float, float]:
        min_x = bounds.get("min_x", 0.0)
        max_x = bounds.get("max_x", 1.0)
        min_y = bounds.get("min_y", 0.0)
        max_y = bounds.get("max_y", 1.0)
        span_x = max(0.2, max_x - min_x)
        span_y = max(0.2, max_y - min_y)
        ux = (x - min_x) / span_x
        uy = (y - min_y) / span_y
        return max(0.0, min(1.0, ux)), max(0.0, min(1.0, uy))

    @classmethod
    def classify_zone(cls, x: float, y: float, cal: dict[str, Any]) -> tuple[str, Optional[str]]:
        """Classify a raw normalized contact into:
        - ("corner", "top_left"|"top_right"|"bottom_left"|"bottom_right")
        - ("edge", "top"|"bottom"|"left"|"right")
        - ("center", None)
        """
        ux, uy = cls.map_to_calibrated(x, y, cal["bounds"])
        sw = cal["strip_width"]
        dz = cal.get("corner_dead_zone", 0.16)

        # Seamless corner boxes match the UI canvas exactly (no gap/overlap at any slider value)
        tl_w, tl_h = max(dz, sw["left"]), max(dz, sw["top"])
        tr_w, tr_h = max(dz, sw["right"]), max(dz, sw["top"])
        bl_w, bl_h = max(dz, sw["left"]), max(dz, sw["bottom"])
        br_w, br_h = max(dz, sw["right"]), max(dz, sw["bottom"])

        if ux <= tl_w and uy <= tl_h:
            return ("corner", "top_left")
        if ux >= 1.0 - tr_w and uy <= tr_h:
            return ("corner", "top_right")
        if ux <= bl_w and uy >= 1.0 - bl_h:
            return ("corner", "bottom_left")
        if ux >= 1.0 - br_w and uy >= 1.0 - br_h:
            return ("corner", "bottom_right")

        candidates: list[tuple[float, str]] = []
        if uy <= sw["top"]:
            candidates.append((uy / max(0.01, sw["top"]), "top"))
        if uy >= 1.0 - sw["bottom"]:
            candidates.append(((1.0 - uy) / max(0.01, sw["bottom"]), "bottom"))
        if ux <= sw["left"]:
            candidates.append((ux / max(0.01, sw["left"]), "left"))
        if ux >= 1.0 - sw["right"]:
            candidates.append(((1.0 - ux) / max(0.01, sw["right"]), "right"))

        if not candidates:
            return ("center", None)

        candidates.sort(key=lambda item: item[0])
        return ("edge", candidates[0][1])

    def process_contacts(self, contacts: list[dict[str, Any]]) -> dict[str, Any]:
        """Process a frame of contacts and return live edge/corner status."""
        cfg = self._get_config()
        cal = cfg["calibration"]
        app_enabled = bool(cfg.get("enabled", True))

        primary_zone = "idle"
        primary_target: Optional[str] = None
        if contacts:
            c0 = contacts[0]
            primary_zone, primary_target = self.classify_zone(c0["x"], c0["y"], cal)

        if not app_enabled or not self.armed:
            if self.active_edge is not None or self.active_corner is not None:
                self._release_lock(allow_button=False)
            return self.status(primary_zone, primary_target)

        if not contacts:
            if self.active_edge is not None or self.active_corner is not None:
                self._release_lock(allow_button=True)
            return self.status("idle", None)

        # Already locked to a corner button
        if self.locked_contact_id is not None and self.active_corner is not None:
            tracked = next((c for c in contacts if c["id"] == self.locked_contact_id), None)
            if tracked is None:
                self._release_lock(allow_button=True)
            else:
                ux, uy = self.map_to_calibrated(tracked["x"], tracked["y"], cal["bounds"])
                self._total_travel += abs(ux - self._last_x) + abs(uy - self._last_y)
                self._last_x = ux
                self._last_y = uy
                # Cancel button if user slides far out of the corner
                zone, target = self.classify_zone(tracked["x"], tracked["y"], cal)
                if self._total_travel >= 0.08 or (zone != "corner" or target != self.active_corner):
                    self._release_lock(allow_button=False)
                else:
                    return self.status("corner", self.active_corner)

        # Already locked to an edge slide strip
        if self.locked_contact_id is not None and self.active_edge is not None:
            tracked = next((c for c in contacts if c["id"] == self.locked_contact_id), None)
            if tracked is None:
                self._release_lock(allow_button=False)
            else:
                ec = cfg["edges"].get(self.active_edge, {})
                if not ec.get("enabled", False) or ec.get("action", "none") == "none":
                    self._release_lock(allow_button=False)
                else:
                    ux, uy = self.map_to_calibrated(tracked["x"], tracked["y"], cal["bounds"])
                    axis_val = ux if self.active_edge in ("top", "bottom") else uy
                    delta = axis_val - self._last_axis
                    self._last_axis = axis_val
                    self._total_travel += abs(delta)

                    sens = float(ec.get("sensitivity", 1.0))
                    invert = bool(ec.get("invert", False))
                    thresh = max(0.006, float(ec.get("step_threshold", 0.025)) / max(0.2, sens))

                    signed_delta = -delta if invert else delta
                    self._accum += signed_delta

                    if abs(self._accum) >= thresh:
                        direction = 1 if self._accum > 0 else -1
                        steps = min(int(abs(self._accum) // thresh), 6)
                        self._accum -= direction * steps * thresh
                        self._last_pulse_ts = time.monotonic()
                        self._last_step_dir = direction
                        self._last_step_edge = self.active_edge
                        self._on_step(
                            EdgeStepEvent(
                                edge=self.active_edge,
                                action=ec["action"],
                                direction=direction,
                                steps=steps,
                                delta=signed_delta,
                                normalized_pos=axis_val,
                            )
                        )
                    return self.status("edge", self.active_edge)

        # Acquire lock on an enabled corner button or edge slide strip
        for c in contacts:
            zone, target = self.classify_zone(c["x"], c["y"], cal)
            if zone == "corner" and target is not None:
                cc = cfg["corners"].get(target, {})
                if cc.get("enabled", False) and cc.get("action", "none") != "none":
                    ux, uy = self.map_to_calibrated(c["x"], c["y"], cal["bounds"])
                    self.locked_contact_id = c["id"]
                    self.active_corner = target
                    self.active_edge = None
                    self._last_x = ux
                    self._last_y = uy
                    self._total_travel = 0.0
                    self._touch_down_time = time.monotonic()
                    return self.status("corner", target)
            elif zone == "edge" and target is not None:
                ec = cfg["edges"].get(target, {})
                if ec.get("enabled", False) and ec.get("action", "none") != "none":
                    ux, uy = self.map_to_calibrated(c["x"], c["y"], cal["bounds"])
                    axis_val = ux if target in ("top", "bottom") else uy
                    self.locked_contact_id = c["id"]
                    self.active_edge = target
                    self.active_corner = None
                    self._last_axis = axis_val
                    self._accum = 0.0
                    self._total_travel = 0.0
                    self._touch_down_time = time.monotonic()
                    return self.status("edge", target)

        return self.status(primary_zone, primary_target)

    def status(self, hover_zone: str = "idle", hover_edge: Optional[str] = None) -> dict[str, Any]:
        now = time.monotonic()
        pulse = max(0.0, 1.0 - (now - self._last_pulse_ts) / 0.24) if self._last_pulse_ts else 0.0
        return {
            "armed": self.armed,
            "active_edge": self.active_edge,
            "active_corner": self.active_corner,
            "hover_zone": hover_zone,
            "hover_edge": hover_edge,
            "pulse": round(pulse, 3),
            "pulse_edge": self._last_step_edge if pulse > 0 else None,
            "pulse_dir": self._last_step_dir if pulse > 0 else 0,
        }
