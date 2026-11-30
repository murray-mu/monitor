"""FastAPI application: camera streaming, snapshots, recording and events."""

from __future__ import annotations

import asyncio
import hmac
import socket
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qs

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from .camera import CameraManager, CameraSource
from .config import APP_NAME, VERSION, Settings
from .storage import delete_file, disk_usage, list_files, safe_child, save_bytes, timestamp_slug

STATIC_DIR = Path(__file__).parent / "static"
COOKIE_NAME = "monitor_token"


def _lan_addresses() -> list[str]:
    addresses: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127."):
                addresses.add(ip)
    except OSError:
        pass
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("8.8.8.8", 80))
        address = probe.getsockname()[0]
        if address and not address.startswith("127."):
            addresses.add(address)
    except OSError:
        pass
    finally:
        probe.close()
    return sorted(addresses)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    manager = CameraManager(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        settings.ensure_dirs()
        await asyncio.to_thread(manager.scan, True)
        ports = settings.port
        print(f"\n  {APP_NAME} v{VERSION}")
        print(f"  本机访问:   http://127.0.0.1:{ports}")
        for address in _lan_addresses():
            print(f"  局域网访问: http://{address}:{ports}")
        if settings.fake_camera:
            print("  演示模式:   已启用虚拟摄像头（MONITOR_FAKE_CAMERA=1）")
        if settings.token:
            print("  访问口令:   已开启（打开页面后输入 MONITOR_TOKEN）")
        print("  按 Ctrl+C 停止服务\n", flush=True)
        try:
            yield
        finally:
            manager.stop_all()

    app = FastAPI(title=APP_NAME, version=VERSION, lifespan=lifespan)
    app.state.settings = settings
    app.state.manager = manager

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    # ------------------------------------------------------------------ auth
    @app.middleware("http")
    async def auth_middleware(request: Request, call_next):
        if not settings.token:
            return await call_next(request)

        path = request.url.path
        if path in {"/login", "/healthz", "/favicon.ico"} or path.startswith("/static/"):
            return await call_next(request)

        supplied = (
            request.query_params.get("token")
            or request.headers.get("x-monitor-token")
            or request.cookies.get(COOKIE_NAME)
            or ""
        )
        if supplied and hmac.compare_digest(supplied, settings.token):
            response = await call_next(request)
            if request.query_params.get("token"):
                response.set_cookie(
                    COOKIE_NAME, settings.token, httponly=True, samesite="lax", max_age=7 * 24 * 3600
                )
            return response

        if path.startswith("/api/"):
            return JSONResponse({"detail": "未授权：缺少或错误的访问口令"}, status_code=401)
        return RedirectResponse("/login")

    # ------------------------------------------------------------------ helpers
    def resolve_device(device_id: str | None) -> CameraSource:
        target = device_id or manager.default_device_id()
        if not target:
            raise HTTPException(status_code=404, detail="没有检测到可用的摄像头")
        try:
            return manager.source(target)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"摄像头 {target} 不存在")
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    # ------------------------------------------------------------------ pages
    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/login", include_in_schema=False)
    def login_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "login.html", headers={"Cache-Control": "no-cache"})

    @app.post("/login", include_in_schema=False)
    async def login_submit(request: Request):
        raw = (await request.body()).decode("utf-8", "ignore")
        token = parse_qs(raw).get("token", [""])[0].strip() or request.query_params.get("token", "").strip()
        if settings.token and token and hmac.compare_digest(token, settings.token):
            response = RedirectResponse("/", status_code=303)
            response.set_cookie(
                COOKIE_NAME, settings.token, httponly=True, samesite="lax", max_age=7 * 24 * 3600
            )
            return response
        return HTMLResponse(
            (STATIC_DIR / "login.html").read_text(encoding="utf-8").replace(
                "<!--ERROR-->", '<p class="login-error">访问口令不正确，请重试</p>'
            ),
            status_code=401,
        )

    @app.get("/logout", include_in_schema=False)
    def logout() -> RedirectResponse:
        response = RedirectResponse("/login")
        response.delete_cookie(COOKIE_NAME)
        return response

    # ------------------------------------------------------------------ api
    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True, "app": APP_NAME, "version": VERSION, "fakeCamera": settings.fake_camera}

    @app.get("/api/devices")
    def devices() -> dict:
        return {"devices": manager.devices()}

    @app.post("/api/devices/refresh")
    def refresh_devices() -> dict:
        return {"devices": manager.scan(probe=True)}

    @app.get("/api/status")
    def status() -> dict:
        payload = manager.status()
        payload.update(
            {
                "app": APP_NAME,
                "version": VERSION,
                "storage": disk_usage(settings.data_dir),
                "serverTime": time.time(),
            }
        )
        return payload

    @app.get("/api/stream")
    async def stream(request: Request, device: str = "", frames: int = 0):
        source = resolve_device(device or None)
        boundary = "frame"

        async def generator():
            last_seq = 0
            sent = 0
            while True:
                if await request.is_disconnected():
                    break
                jpeg, seq, _error = await run_in_threadpool(source.wait_frame, last_seq, 2.0)
                if jpeg is None or seq == last_seq:
                    continue
                last_seq = seq
                header = (
                    f"--{boundary}\r\n"
                    "Content-Type: image/jpeg\r\n"
                    f"Content-Length: {len(jpeg)}\r\n\r\n"
                ).encode("ascii")
                yield header + jpeg + b"\r\n"
                sent += 1
                if frames and sent >= frames:
                    break

        return StreamingResponse(
            generator(),
            media_type=f"multipart/x-mixed-replace; boundary={boundary}",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no", "Connection": "close"},
        )

    @app.get("/api/snapshot")
    def snapshot(device: str = "", download: int = 0) -> Response:
        source = resolve_device(device or None)
        try:
            data = source.snapshot()
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        headers = {"Cache-Control": "no-store"}
        if download:
            headers["Content-Disposition"] = f'attachment; filename="snapshot-{timestamp_slug()}.jpg"'
        return Response(content=data, media_type="image/jpeg", headers=headers)

    @app.post("/api/snapshot/save")
    def snapshot_save(device: str = "") -> dict:
        source = resolve_device(device or None)
        try:
            data = source.snapshot()
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        name = f"snap-{timestamp_slug()}-{int(time.time() * 1000) % 1000:03d}-{source.info.id}.jpg"
        save_bytes(settings.snapshots_dir, name, data)
        return {"ok": True, "name": name, "url": f"/api/snapshots/{name}"}

    @app.get("/api/snapshots")
    def snapshots() -> dict:
        items = list_files(settings.snapshots_dir, (".jpg", ".jpeg", ".png"))
        for item in items:
            item["url"] = f"/api/snapshots/{item['name']}"
        return {"items": items}

    @app.get("/api/snapshots/{name}")
    def snapshot_file(name: str) -> FileResponse:
        return FileResponse(safe_child(settings.snapshots_dir, name))

    @app.delete("/api/snapshots/{name}")
    def snapshot_delete(name: str) -> dict:
        delete_file(settings.snapshots_dir, name)
        return {"ok": True}

    @app.post("/api/record/start")
    def record_start(device: str = "") -> dict:
        source = resolve_device(device or None)
        name = f"rec-{timestamp_slug()}-{int(time.time() * 1000) % 1000:03d}-{source.info.id}.mp4"
        try:
            info = source.start_recording(settings.recordings_dir / name)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        return {"ok": True, **info}

    @app.post("/api/record/stop")
    def record_stop(device: str = "") -> dict:
        target = device or manager.default_device_id()
        if not target:
            raise HTTPException(status_code=404, detail="没有可用的摄像头")
        try:
            source = manager.source(target, autostart=False)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"摄像头 {target} 不存在")
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        info = source.stop_recording()
        if info is None:
            raise HTTPException(status_code=409, detail="当前没有进行中的录像")
        return {"ok": True, **info}

    @app.get("/api/recordings")
    def recordings() -> dict:
        items = list_files(settings.recordings_dir, (".mp4", ".webm", ".avi"))
        for item in items:
            item["url"] = f"/api/recordings/{item['name']}"
        return {"items": items}

    @app.get("/api/recordings/{name}")
    def recording_file(name: str) -> FileResponse:
        return FileResponse(safe_child(settings.recordings_dir, name))

    @app.delete("/api/recordings/{name}")
    def recording_delete(name: str) -> dict:
        delete_file(settings.recordings_dir, name)
        return {"ok": True}

    @app.get("/api/motion")
    def motion_state(device: str = "") -> dict:
        source = resolve_device(device or None)
        state = source.motion_state()
        state["enabled"] = source.motion_enabled()
        return state

    @app.post("/api/motion")
    def motion_toggle(device: str = "", enabled: bool = True) -> dict:
        source = resolve_device(device or None)
        source.set_motion(enabled)
        return {"ok": True, "enabled": enabled, "device": source.info.id}

    @app.get("/api/events")
    def events(limit: int = 50) -> dict:
        items = manager.events()[: max(1, min(limit, 200))]
        for item in items:
            item["url"] = f"/api/events/{item['name']}"
        return {"items": items}

    @app.delete("/api/events")
    def events_clear() -> dict:
        manager.clear_events()
        return {"ok": True}

    @app.get("/api/events/{name}")
    def event_file(name: str) -> FileResponse:
        return FileResponse(safe_child(settings.events_dir, name))

    return app


app = create_app()
