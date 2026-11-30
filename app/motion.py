"""Lightweight background-subtraction motion detector."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import cv2
import numpy as np


@dataclass(slots=True)
class MotionState:
    motion: bool = False
    boxes: list[dict] = field(default_factory=list)
    area: int = 0
    score: float = 0.0
    changed_at: float = 0.0

    def to_dict(self) -> dict:
        return {
            "motion": self.motion,
            "boxes": self.boxes,
            "area": self.area,
            "score": round(self.score, 4),
            "changedAt": self.changed_at,
        }


class MotionDetector:
    """Compares each frame against a slowly-adapting background model."""

    def __init__(self, min_area: int = 1200, threshold: int = 25, width: int = 320) -> None:
        self.min_area = min_area
        self.threshold = threshold
        self.width = width
        self._background: np.ndarray | None = None
        self._kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))

    def reset(self) -> None:
        self._background = None

    def detect(self, frame: np.ndarray) -> MotionState:
        height, width = frame.shape[:2]
        if width < 2 or height < 2:
            return MotionState()

        scale = width / float(self.width) if width > self.width else 1.0
        if scale != 1.0:
            small = cv2.resize(frame, (self.width, max(2, int(height / scale))), interpolation=cv2.INTER_AREA)
        else:
            small = frame

        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (5, 5), 0)
        gray_f = gray.astype(np.float32)

        if self._background is None or self._background.shape != gray_f.shape:
            self._background = gray_f.copy()
            return MotionState()

        diff = cv2.absdiff(gray, cv2.convertScaleAbs(self._background))
        _, mask = cv2.threshold(diff, self.threshold, 255, cv2.THRESH_BINARY)
        mask = cv2.dilate(mask, self._kernel, iterations=2)

        # Adapt slowly so static objects fade out, but keep recent motion intact.
        cv2.accumulateWeighted(gray_f, self._background, 0.05)

        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes: list[dict] = []
        total_area = 0.0
        scale_sq = scale * scale
        sw, sh = small.shape[1], small.shape[0]

        for contour in contours:
            scaled_area = cv2.contourArea(contour) * scale_sq
            if scaled_area < self.min_area:
                continue
            x, y, w, h = cv2.boundingRect(contour)
            total_area += scaled_area
            boxes.append(
                {
                    "x": round(x / sw, 4),
                    "y": round(y / sh, 4),
                    "w": round(w / sw, 4),
                    "h": round(h / sh, 4),
                }
            )

        boxes.sort(key=lambda box: box["w"] * box["h"], reverse=True)
        return MotionState(
            motion=bool(boxes),
            boxes=boxes[:8],
            area=int(total_area),
            score=total_area / float(width * height) if width * height else 0.0,
            changed_at=time.time(),
        )
