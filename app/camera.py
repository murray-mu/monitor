"""Camera discovery, threaded capture, MJPEG framing and recording."""

from __future__ import annotations

import glob
import platform
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .config import Settings
from .motion import MotionDetector, MotionState


@dataclass(slots=True)
class DeviceInfo:
    id: str
    name: str
    index: int
    backend: str
    available: bool = True
    detail: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "index": self.index,
            "backend": self.backend,
            "available": self.available,
            "detail": self.detail,
        }


def _platform_backend() -> tuple[str, int]:
    system = platform.system()
    if system == "Linux":
        return "V4L2", cv2.CAP_V4L2
    if system == "Windows":
        return "DirectShow", cv2.CAP_DSHOW
    if system == "Darwin":
        return "AVFoundation", cv2.CAP_AVFOUNDATION
    return "Auto", cv2.CAP_ANY


def _linux_device_name(index: int) -> str:
    try:
        raw = Path(f"/sys/class/video4linux/video{index}/name").read_text(encoding="utf-8", errors="ignore")
        return raw.strip() or f"摄像头 {index}"
    except OSError:
        return f"摄像头 {index}"


def _linux_indices(limit: int) -> list[int]:
    indices: set[int] = set()
    for path in glob.glob("/dev/video*"):
        try:
            indices.add(int(path.rsplit("video", 1)[1]))
        except (IndexError, ValueError):
            continue
    return sorted(indices)[:limit]


def _probe(index: int) -> tuple[bool, str, str]:
    """Try to open a physical camera and read one frame."""
    _label, backend = _platform_backend()
    attempts = [backend]
    if platform.system() == "Windows":
        attempts.append(cv2.CAP_MSMF)
    if backend != cv2.CAP_ANY:
        attempts.append(cv2.CAP_ANY)

    last_error = "未检测到摄像头"
    for attempt in attempts:
        cap = None
        try:
            cap = cv2.VideoCapture(index, attempt)
            if not cap.isOpened():
                last_error = "无法打开设备"
                continue
            ok, frame = cap.read()
            if not ok or frame is None:
                last_error = "无视频信号（可能被其他程序占用）"
                continue
            return True, f"{frame.shape[1]}x{frame.shape[0]}", ""
        except Exception as exc:  # pragma: no cover - hardware dependent
            last_error = str(exc)
        finally:
            if cap is not None:
                cap.release()
    return False, "", last_error


def scan_devices(settings: Settings, probe: bool = True) -> list[DeviceInfo]:
    if settings.fake_camera:
        return [
            DeviceInfo("demo0", "演示摄像头 A（彩色）", 0, "Demo", True, "虚拟测试画面"),
            DeviceInfo("demo1", "演示摄像头 B（夜视）", 1, "Demo", True, "虚拟测试画面"),
        ]

    system = platform.system()
    label, _backend = _platform_backend()
    devices: list[DeviceInfo] = []

    if system == "Linux":
        for index in _linux_indices(settings.scan_limit):
            available, detail, error = (True, "", "") if not probe else _probe(index)
            devices.append(
                DeviceInfo(
                    id=f"cam{index}",
                    name=_linux_device_name(index),
                    index=index,
                    backend=label,
                    available=available,
                    detail=detail or error,
                )
            )
    else:
        for index in range(settings.scan_limit):
            available, detail, error = (True, "", "") if not probe else _probe(index)
            if probe and not available:
                continue
            devices.append(
                DeviceInfo(
                    id=f"cam{index}",
                    name=f"摄像头 {index}",
                    index=index,
                    backend=label,
                    available=available,
                    detail=detail or error,
                )
            )
    return devices


class FakeCapture:
    """Animated test pattern used when no hardware is available."""

    def __init__(self, width: int = 960, height: int = 540, style: str = "color") -> None:
        self.width = width
        self.height = height
        self.style = style
        self._start = time.time()
        yy, xx = np.mgrid[0:height, 0:width]
        if style == "night":
            base = np.dstack(
                [
                    (18 + 20 * yy / height).astype(np.uint8),
                    (28 + 45 * yy / height).astype(np.uint8),
                    (16 + 12 * xx / width).astype(np.uint8),
                ]
            )
        else:
            base = np.dstack(
                [
                    (45 + 70 * xx / width).astype(np.uint8),
                    (35 + 60 * yy / height).astype(np.uint8),
                    (85 + 90 * (1 - xx / width)).astype(np.uint8),
                ]
            )
        for x in range(0, width, 96):
            cv2.line(base, (x, 0), (x, height), (255, 255, 255), 1)
        for y in range(0, height, 96):
            cv2.line(base, (0, y), (width, y), (255, 255, 255), 1)
        self._base = base.astype(np.uint8)

    def isOpened(self) -> bool:  # noqa: N802 - OpenCV-compatible name
        return True

    def get(self, prop: int) -> float:  # noqa: N802
        if prop == cv2.CAP_PROP_FPS:
            return 15.0
        if prop == cv2.CAP_PROP_FRAME_WIDTH:
            return float(self.width)
        if prop == cv2.CAP_PROP_FRAME_HEIGHT:
            return float(self.height)
        return 0.0

    def release(self) -> None:
        return None

    def read(self) -> tuple[bool, np.ndarray]:
        elapsed = time.time() - self._start
        frame = self._base.copy()

        cx = int((0.5 + 0.34 * np.sin(elapsed * 0.9)) * self.width)
        cy = int((0.5 + 0.24 * np.sin(elapsed * 1.7)) * self.height)
        color = (70, 210, 240) if self.style == "night" else (90, 220, 170)
        cv2.circle(frame, (cx, cy), 58, color, -1, lineType=cv2.LINE_AA)
        cv2.circle(frame, (cx, cy), 58, (255, 255, 255), 2, lineType=cv2.LINE_AA)

        clock = time.strftime("%H:%M:%S")
        cv2.putText(frame, f"{clock}.{int((elapsed % 1) * 10)}", (28, 52), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (255, 255, 255), 2, cv2.LINE_AA)
        cv2.putText(frame, "DEMO CAMERA", (28, self.height - 34), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2, cv2.LINE_AA)
        cv2.putText(frame, f"frame {int(elapsed * 15) % 100000}", (self.width - 250, 44), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (230, 230, 230), 1, cv2.LINE_AA)

        return True, frame


class Recorder:
    """Writes captured frames to an MP4 file."""

    def __init__(self, path: Path, fps: float, size: tuple[int, int]) -> None:
        self.path = path
        self.fps = max(1.0, float(fps))
        self.size = size
        self.frames = 0
        self.started_at = time.time()
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        self._writer = cv2.VideoWriter(str(path), fourcc, self.fps, size)
        if not self._writer.isOpened():
            raise RuntimeError("无法创建录像文件（缺少 MP4 编码器）")

    def write(self, frame: np.ndarray) -> None:
        if (frame.shape[1], frame.shape[0]) != self.size:
            frame = cv2.resize(frame, self.size)
        self._writer.write(frame)
        self.frames += 1

    def close(self) -> dict:
        self._writer.release()
        seconds = time.time() - self.started_at
        return {
            "name": self.path.name,
            "frames": self.frames,
            "seconds": round(seconds, 1),
            "size": self.path.stat().st_size if self.path.exists() else 0,
        }


class CameraSource:
    """One camera, captured in a background thread with a latest-frame buffer."""

    def __init__(self, info: DeviceInfo, settings: Settings, on_motion=None) -> None:
        self.info = info
        self.settings = settings
        self._on_motion = on_motion
        self._cap = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._cond = threading.Condition()
        self._jpeg: bytes | None = None
        self._frame: np.ndarray | None = None
        self._seq = 0
        self._timestamps: deque[float] = deque(maxlen=40)
        self._fps = 0.0
        self._error = ""
        self._width = 0
        self._height = 0
        self._recorder: Recorder | None = None
        self._recorder_started = 0.0
        self._recorder_name = ""
        self._motion_enabled = False
        self._motion_state = MotionState()
        self._detector = MotionDetector(min_area=settings.motion_min_area)
        self._last_event_at = 0.0

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> "CameraSource":
        if self._thread and self._thread.is_alive():
            return self
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name=f"camera-{self.info.id}", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        self._release_capture()
        recorder = self._recorder
        self._recorder = None
        if recorder:
            try:
                recorder.close()
            except Exception:
                pass

    def _release_capture(self) -> None:
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
            self._cap = None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    # ------------------------------------------------------------------ capture
    def _open(self):
        if self.info.backend == "Demo":
            return FakeCapture(style="night" if self.info.id.endswith("1") else "color")

        _label, preferred = _platform_backend()
        attempts = [preferred, cv2.CAP_ANY]
        if platform.system() == "Windows":
            attempts.insert(1, cv2.CAP_MSMF)

        for backend in attempts:
            cap = cv2.VideoCapture(self.info.index, backend)
            if not cap.isOpened():
                cap.release()
                continue
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.settings.capture_width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.settings.capture_height)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            return cap
        return None

    def _loop(self) -> None:
        failures = 0
        interval = 1.0 / max(1, self.settings.max_fps)
        while not self._stop.is_set():
            if self._cap is None:
                self._cap = self._open()
                if self._cap is None:
                    with self._cond:
                        self._error = "无法打开摄像头，请检查设备连接或是否被其他程序占用"
                        self._cond.notify_all()
                    time.sleep(2.0)
                    continue

            try:
                ok, frame = self._cap.read()
            except Exception as exc:  # camera drivers can raise mid-stream
                ok, frame = False, None
                with self._cond:
                    self._error = f"采集异常：{exc}"
                    self._cond.notify_all()
            if not ok or frame is None:
                failures += 1
                if failures >= 5:
                    self._release_capture()
                    failures = 0
                    with self._cond:
                        self._error = "视频信号中断，正在重连…"
                        self._cond.notify_all()
                    time.sleep(0.5)
                continue

            failures = 0
            started = time.time()
            height, width = frame.shape[:2]
            encoded, buffer = cv2.imencode(
                ".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), self.settings.jpeg_quality]
            )
            if not encoded:
                continue

            with self._cond:
                self._frame = frame
                self._jpeg = buffer.tobytes()
                self._seq += 1
                self._timestamps.append(started)
                self._width = width
                self._height = height
                self._error = ""
                if len(self._timestamps) >= 2:
                    span = self._timestamps[-1] - self._timestamps[0]
                    if span > 0:
                        self._fps = (len(self._timestamps) - 1) / span
                self._cond.notify_all()

            recorder = self._recorder
            if recorder is not None:
                try:
                    recorder.write(frame)
                except Exception:
                    pass

            if self._motion_enabled:
                state = self._detector.detect(frame)
                with self._cond:
                    self._motion_state = state
                if state.motion and self._on_motion is not None:
                    self._on_motion(self, frame, state)

            elapsed = time.time() - started
            if elapsed < interval:
                time.sleep(interval - elapsed)

    # ------------------------------------------------------------------ readers
    def wait_frame(self, last_seq: int, timeout: float = 2.0) -> tuple[bytes | None, int, str]:
        with self._cond:
            if self._seq == last_seq:
                self._cond.wait(timeout)
            return self._jpeg, self._seq, self._error

    def _wait_for_frame(self, timeout: float) -> bool:
        with self._cond:
            if self._jpeg is not None:
                return True
            self._cond.wait_for(lambda: self._jpeg is not None, timeout)
            return self._jpeg is not None

    def snapshot(self, timeout: float = 3.0) -> bytes:
        if not self._wait_for_frame(timeout):
            raise RuntimeError(self._error or "摄像头暂无画面，请稍后重试")
        with self._cond:
            if self._jpeg is None:
                raise RuntimeError(self._error or "摄像头暂无画面，请稍后重试")
            return self._jpeg

    def frame_size(self) -> tuple[int, int]:
        with self._cond:
            return self._width, self._height

    def fps(self) -> float:
        with self._cond:
            return round(self._fps, 1)

    def error(self) -> str:
        with self._cond:
            return self._error

    # ------------------------------------------------------------------ recording
    def start_recording(self, path: Path) -> dict:
        self._wait_for_frame(3.0)
        with self._cond:
            frame = self._frame
            width, height = self._width, self._height
            # Early samples are noisy; fall back to the configured rate for short clips.
            fps = self._fps if len(self._timestamps) >= 10 else float(self.settings.max_fps)
        if frame is None or width == 0:
            raise RuntimeError("摄像头尚未就绪，无法开始录像")
        if self._recorder is not None:
            raise RuntimeError("当前摄像头已在录像中")

        recorder = Recorder(path, fps=fps, size=(width, height))
        self._recorder = recorder
        self._recorder_started = time.time()
        self._recorder_name = path.name
        return {"name": path.name, "fps": round(fps, 1), "width": width, "height": height}

    def stop_recording(self) -> dict | None:
        recorder = self._recorder
        if recorder is None:
            return None
        self._recorder = None
        result = recorder.close()
        self._recorder_name = ""
        return result

    def recording_info(self) -> dict | None:
        recorder = self._recorder
        if recorder is None:
            return None
        return {
            "name": self._recorder_name,
            "seconds": round(time.time() - self._recorder_started, 1),
            "frames": recorder.frames,
        }

    # ------------------------------------------------------------------ motion
    def set_motion(self, enabled: bool) -> None:
        if enabled and not self._motion_enabled:
            self._detector.reset()
        self._motion_enabled = enabled
        if not enabled:
            with self._cond:
                self._motion_state = MotionState()

    def motion_enabled(self) -> bool:
        return self._motion_enabled

    def motion_state(self) -> dict:
        with self._cond:
            return self._motion_state.to_dict()

    # ------------------------------------------------------------------ status
    def status(self) -> dict:
        width, height = self.frame_size()
        return {
            **self.info.to_dict(),
            "running": self.running,
            "fps": self.fps(),
            "width": width,
            "height": height,
            "lastError": self.error(),
            "motionEnabled": self._motion_enabled,
            "motion": self.motion_state()["motion"],
            "recording": self.recording_info(),
        }


class CameraManager:
    """Owns device list and live sources; exposes motion events."""

    MAX_EVENTS = 200

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.started_at = time.time()
        self._devices: list[DeviceInfo] = []
        self._sources: dict[str, CameraSource] = {}
        self._lock = threading.RLock()
        self._events: deque[dict] = deque(maxlen=self.MAX_EVENTS)
        self._event_lock = threading.Lock()

    # ------------------------------------------------------------------ devices
    def scan(self, probe: bool = True) -> list[dict]:
        devices = scan_devices(self.settings, probe=probe)
        with self._lock:
            self._devices = devices
            by_id = {device.id: device for device in devices}
            for device_id, source in self._sources.items():
                if device_id in by_id:
                    source.info = by_id[device_id]
        return [device.to_dict() for device in devices]

    def devices(self) -> list[dict]:
        with self._lock:
            if not self._devices:
                self.scan(probe=False)
            return [device.to_dict() for device in self._devices]

    def device(self, device_id: str) -> DeviceInfo:
        with self._lock:
            if not self._devices:
                self.scan(probe=False)
            for device in self._devices:
                if device.id == device_id:
                    return device
        raise KeyError(device_id)

    def default_device_id(self) -> str | None:
        for device in self.devices():
            if device["available"]:
                return device["id"]
        return None

    def source(self, device_id: str, autostart: bool = True) -> CameraSource:
        info = self.device(device_id)
        if not info.available:
            raise RuntimeError(info.detail or "该摄像头当前不可用")
        with self._lock:
            source = self._sources.get(device_id)
            if source is None:
                source = CameraSource(info, self.settings, on_motion=self._handle_motion)
                self._sources[device_id] = source
        if autostart:
            source.start()
        return source

    # ------------------------------------------------------------------ motion
    def _handle_motion(self, source: CameraSource, frame: np.ndarray, state: MotionState) -> None:
        now = time.time()
        if now - source._last_event_at < self.settings.motion_cooldown:
            return
        source._last_event_at = now

        name = f"event-{time.strftime('%Y%m%d-%H%M%S')}-{source.info.id}-{int(now * 1000) % 1000}.jpg"
        try:
            encoded, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
            if not encoded:
                return
            self.settings.events_dir.mkdir(parents=True, exist_ok=True)
            (self.settings.events_dir / name).write_bytes(buffer.tobytes())
        except OSError:
            return

        event = {
            "id": name,
            "name": name,
            "time": now,
            "deviceId": source.info.id,
            "deviceName": source.info.name,
            "score": round(state.score, 4),
            "boxes": state.boxes,
            "url": f"events/{name}",
        }
        with self._event_lock:
            self._events.appendleft(event)

    def events(self) -> list[dict]:
        with self._event_lock:
            return list(self._events)

    def clear_events(self) -> None:
        with self._event_lock:
            self._events.clear()

    # ------------------------------------------------------------------ status
    def status(self) -> dict:
        devices = self.devices()
        active: dict[str, dict] = {}
        with self._lock:
            for device_id, source in self._sources.items():
                active[device_id] = source.status()
        return {
            "uptime": round(time.time() - self.started_at, 0),
            "devices": devices,
            "active": active,
            "fakeCamera": self.settings.fake_camera,
        }

    def stop_all(self) -> None:
        with self._lock:
            sources = list(self._sources.values())
            self._sources.clear()
        for source in sources:
            source.stop()
