# 视野 · WebCam Monitor

用 Windows 或 Linux 电脑自带的摄像头，在浏览器里实时监控。

服务跑在插着摄像头的电脑上，同一局域网的手机、平板、另一台电脑打开网页就能看，不需要安装任何客户端或插件。

## 功能

- **自动发现摄像头**：Linux 走 V4L2（`/dev/video*`），Windows 走 DirectShow / MSMF，启动时自动枚举并检测可用性
- **网页实时预览**：服务端采集，MJPEG 推流，浏览器 `<img>` 直接显示，延迟约 0.2～0.5 秒
- **截图**：一键保存到 `data/snapshots/`，支持下载和删除
- **录像**：网页上开始 / 停止，生成 MP4 保存到 `data/recordings/`，可回放、下载
- **移动侦测**：背景差分算法，检测到移动时记录事件截图，可开启浏览器报警音
- **多端观看**：同一时间多台设备打开页面互不影响
- **访问口令**：可选，防止同网段其他人随意查看
- **演示模式**：没有摄像头也能用虚拟画面体验全部功能

## 工作原理

```
┌──────────────┐   V4L2 / DirectShow   ┌──────────────────┐   MJPEG over HTTP   ┌──────────┐
│ USB / 内置摄像头 │ ───────────────────▶ │ Python + OpenCV  │ ──────────────────▶ │ 浏览器    │
└──────────────┘                       │ FastAPI 服务      │                     │ 手机/电脑 │
                                       └──────────────────┘                     └──────────┘
```

摄像头由服务端程序直接打开，因此浏览器不需要 `getUserMedia` 权限，也不要求 HTTPS；只要两台设备在同一局域网即可。

## 快速开始

### Windows 10 / 11

1. 安装 [Python 3.10+](https://www.python.org/downloads/)（安装时勾选 **Add Python to PATH**）
2. 双击 `start.bat`，首次运行会自动创建虚拟环境并安装依赖
3. 浏览器打开 <http://127.0.0.1:8000>
4. 首次使用需允许桌面应用访问摄像头：**设置 → 隐私和安全性 → 摄像头 → 让桌面应用访问摄像头**

### Linux（Ubuntu / Debian 等）

```bash
sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-pip libgl1 libglib2.0-0

chmod +x start.sh
./start.sh
```

也可以手动运行：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python run.py
```

启动后浏览器打开 <http://127.0.0.1:8000>。

### 在手机 / 另一台电脑上观看

1. 确保两台设备连接**同一个 Wi-Fi / 局域网**
2. 启动日志里会打印局域网地址，例如 `http://192.168.1.23:8000`
3. 手机浏览器打开该地址即可

如果打不开，检查服务器防火墙是否放行 8000 端口：

```bash
# Linux (ufw)
sudo ufw allow 8000/tcp

# Windows（管理员 PowerShell）
netsh advfirewall firewall add rule name="WebCam Monitor" dir=in action=allow protocol=TCP localport=8000
```

> 部分路由器的「AP 隔离 / 访客网络」会阻止设备互访，需要关闭该功能。

### 开启访问口令

```bash
MONITOR_TOKEN=my-secret ./start.sh          # Linux / macOS
```

```powershell
$env:MONITOR_TOKEN="my-secret"; .\start.bat  # Windows PowerShell
```

开启后打开页面需要输入口令，登录状态保持 7 天。

### 没有摄像头时体验（演示模式）

```bash
MONITOR_FAKE_CAMERA=1 python run.py
```

会提供两个虚拟摄像头，推流、截图、录像、移动侦测都可以正常使用。

## 使用说明

| 操作 | 说明 |
| --- | --- |
| 截图 `S` | 保存当前画面到 `data/snapshots/`，下方相册可下载或删除 |
| 录像 `R` | 再次点击停止并生成 MP4，可在「录像文件」中回放 |
| 移动侦测 `M` | 开启后检测到画面变化会记录事件截图；同一次移动 5 秒内只记录一次 |
| 报警音 | 仅在当前浏览器播放提示音，需要页面处于打开状态 |

录像文件与截图都保存在服务端 `data/` 目录，删除操作不可恢复。

## 配置项

所有配置通过环境变量设置：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `MONITOR_HOST` | `0.0.0.0` | 监听地址，只允许本机访问时设为 `127.0.0.1` |
| `MONITOR_PORT` | `8000` | 服务端口 |
| `MONITOR_FAKE_CAMERA` | 关闭 | 设为 `1` 使用虚拟摄像头 |
| `MONITOR_TOKEN` | 空 | 访问口令，留空表示不校验 |
| `MONITOR_DATA_DIR` | `data` | 截图、录像、事件存储目录 |
| `MONITOR_MAX_FPS` | `15` | 推流帧率上限 |
| `MONITOR_JPEG_QUALITY` | `80` | JPEG 质量（30–95），越高越清晰也更占带宽 |
| `MONITOR_WIDTH` / `MONITOR_HEIGHT` | `1280` / `720` | 期望采集分辨率，摄像头会按支持的最接近值协商 |
| `MONITOR_SCAN_LIMIT` | `6` | 扫描的摄像头索引数量 |
| `MONITOR_MOTION_MIN_AREA` | `1200` | 触发移动侦测的最小像素面积 |
| `MONITOR_MOTION_COOLDOWN` | `5` | 两次移动事件的最小间隔（秒） |

## HTTP API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/healthz` | 健康检查 |
| GET | `/api/devices` | 摄像头列表 |
| POST | `/api/devices/refresh` | 重新扫描摄像头 |
| GET | `/api/status` | 服务、设备、帧率、磁盘状态 |
| GET | `/api/stream?device=demo0` | MJPEG 视频流（`frames=N` 只取 N 帧，便于调试） |
| GET | `/api/snapshot?device=demo0&download=1` | 当前画面 JPEG，可下载 |
| POST | `/api/snapshot/save` | 保存截图 |
| GET / DELETE | `/api/snapshots[/{name}]` | 截图列表 / 下载 / 删除 |
| POST | `/api/record/start`、`/api/record/stop` | 开始 / 停止录像 |
| GET / DELETE | `/api/recordings[/{name}]` | 录像列表 / 下载 / 删除 |
| GET / POST | `/api/motion?device=demo0&enabled=true` | 查询 / 开关移动侦测 |
| GET / DELETE | `/api/events` | 移动事件列表 / 清空 |
| GET | `/api/events/{name}` | 事件截图 |

交互式接口文档：<http://127.0.0.1:8000/docs>

## 目录结构

```
monitor/
├── app/
│   ├── camera.py        # 设备枚举、采集线程、推流帧、录像
│   ├── config.py        # 环境变量配置
│   ├── main.py          # FastAPI 路由、鉴权、MJPEG 响应
│   ├── motion.py        # 背景差分移动侦测
│   ├── storage.py       # 文件安全读写与列表
│   └── static/          # 监控页面（HTML / CSS / JS）
├── tests/               # pytest 测试（虚拟摄像头）
├── data/                # 运行时生成：截图、录像、事件
├── run.py               # 本地启动入口
├── start.sh / start.bat # 一键启动脚本
├── Dockerfile
└── requirements.txt
```

## Docker 部署（仅 Linux 宿主机）

```bash
docker build -t webcam-monitor .
docker run -d --name webcam-monitor \
  -p 8000:8000 \
  --device=/dev/video0:/dev/video0 \
  webcam-monitor
```

或使用 `docker compose up -d`。

> Docker Desktop for Windows / macOS 默认无法直接访问宿主机 USB 摄像头，这两种系统建议用 `start.bat` 或直接 `python run.py` 运行。

## 常见问题

**页面一直显示「正在连接摄像头」**

- 确认摄像头没有被 Teams、Zoom、OBS、相机等程序占用（同一摄像头通常只能被一个程序打开）
- Linux 下检查设备是否存在：`ls -l /dev/video*`
- 试试 `MONITOR_FAKE_CAMERA=1` 能否正常出画面，以区分是摄像头问题还是服务问题

**Linux 提示 Permission denied**

```bash
sudo usermod -aG video "$USER"   # 重新登录后生效
```

**Windows 找不到摄像头**

设置 → 隐私和安全性 → 摄像头，确认「让桌面应用访问摄像头」已开启；若笔记本有物理遮挡开关请打开。

**列出了多个摄像头，但某个没有画面**

Linux 上一个摄像头可能同时注册多个 `/dev/video*` 节点（如采集节点和元数据节点），选择能出画面的那个即可。

**手机打不开网页**

确认手机和电脑在同一网段（不是访客网络），并用电脑的局域网 IP 而不是 `127.0.0.1`；检查防火墙和路由器 AP 隔离。

**画面卡顿 / 流量大**

降低 `MONITOR_MAX_FPS`（如 10）、`MONITOR_WIDTH/HEIGHT`（如 960×540）或 `MONITOR_JPEG_QUALITY`（如 70）。MJPEG 的带宽大致为「单帧大小 × 帧率 × 观看人数」。

**端口被占用**

`MONITOR_PORT=8080 python run.py`

## 开发与测试

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

测试使用虚拟摄像头，不需要真实硬件；覆盖推流、截图、录像、移动侦测、鉴权与路径穿越防护。

## 已知限制

- MJPEG 为逐帧 JPEG，带宽高于 H.264/WebRTC，适合局域网内少量观看端；公网访问建议配合 VPN 或反向代理
- 移动侦测基于背景差分，光线突变、摄像头抖动可能误报，可通过 `MONITOR_MOTION_MIN_AREA` 调整灵敏度
- 没有云端存储和多用户账号体系，定位是家庭 / 小型办公室的内网监控工具
