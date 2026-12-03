from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pytest
from fastapi import HTTPException

from app.camera import FakeCapture, scan_devices
from app.config import Settings
from app.motion import MotionDetector
from app.storage import safe_child


def test_fake_capture_produces_bgr_frames():
    capture = FakeCapture(width=320, height=180)
    first_ok, first = capture.read()
    time.sleep(0.2)
    second_ok, second = capture.read()

    assert first_ok and second_ok
    assert first.shape == (180, 320, 3)
    assert first.dtype == np.uint8
    assert not np.array_equal(first, second)


def test_fake_devices_are_listed():
    devices = scan_devices(Settings(fake_camera=True))
    assert [device.id for device in devices] == ["demo0", "demo1"]
    assert all(device.available for device in devices)


def test_motion_detector_flags_a_moving_object():
    detector = MotionDetector(min_area=800)
    background = np.zeros((360, 640, 3), dtype=np.uint8)
    detector.detect(background)

    frame = background.copy()
    frame[120:260, 200:340] = 255
    state = detector.detect(frame)

    assert state.motion is True
    assert state.boxes
    assert state.area > 0


def test_motion_detector_ignores_static_scene():
    detector = MotionDetector(min_area=800)
    frame = np.full((240, 320, 3), 90, dtype=np.uint8)
    detector.detect(frame)
    state = detector.detect(frame)
    assert state.motion is False
    assert state.boxes == []


def test_safe_child_rejects_traversal(tmp_path: Path):
    with pytest.raises(HTTPException):
        safe_child(tmp_path, "../secret.jpg")
    with pytest.raises(HTTPException):
        safe_child(tmp_path, "nested/file.jpg")
    with pytest.raises(HTTPException):
        safe_child(tmp_path, "missing.jpg")
