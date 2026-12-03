"""QQ 协议端（NapCat Shell）部署编排：下载 → 解压 → 启动 → 状态。

设计立场（用户明确要求）：个人秘书 Agent 本身不依赖 QQ——QQ 是**可选渠道**。
所以协议端的安装/启动必须能从控制台自助完成，而不是让用户去克隆别的东西。

部署目录固定 ROOT/.local/napcat（scripts/napcat_local.py 的启动路径读这里），
解压时跳过 config/ 以保留用户配置（webui.json / onebot11*.json / 登录凭据）。

下载用 core.napcat_fetch（并行分段严格校验）；同一时间只允许一个部署任务。
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

logger = logging.getLogger("cs.events")

ROOT = Path(__file__).resolve().parent.parent
DEPLOY_DIR = Path(os.environ.get("NAPCAT_DEPLOY_DIR") or ROOT / ".local" / "napcat")
VERSION_FILE = DEPLOY_DIR / "version.txt"
RUN_LOG = ROOT / ".local" / "logs" / "napcat-deploy.log"

# ---- 协议端运行方式 -------------------------------------------------------
# Windows：下载 NapCat Shell 注入本机 QQ（原有路径，行为不变）。
# Linux：协议端由容器（mlikiowa/napcat-docker）提供，不再下载 Windows 注入包。
# 可用 BIGROBOT_QQ_PROTOCOL_MODE=windows|linux 显式覆盖，便于测试与特殊部署。
COMPOSE_FILE = ROOT / "docs" / "napcat-compose.yaml"


def protocol_mode() -> str:
    forced = (os.environ.get("BIGROBOT_QQ_PROTOCOL_MODE") or "").strip().lower()
    if forced in ("windows", "inject"):
        return "windows"
    if forced in ("linux", "docker"):
        return "linux"
    return "windows" if os.name == "nt" else "linux"


def _docker(*args: str, timeout: int = 60) -> tuple[int, str]:
    """跑一条 docker 命令。没有 docker CLI 时返回 127，不抛异常。"""
    import shutil

    if shutil.which("docker") is None:
        return 127, "未检测到 docker CLI"
    try:
        p = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:  # noqa: BLE001 - 调用方只需要一句人话
        return 1, f"{type(e).__name__}: {e}"


def _linux_installed() -> bool:
    """Linux：3001 在听、容器存在、镜像已拉取、或 WebUI 可达，任一成立即为“已部署”。"""
    if _port_up_at_conf("ONEBOT_WS_URL", "napcat", 3001):
        return True
    rc, out = _docker("ps", "-a", "--filter", "name=napcat", "--format", "{{.Names}}")
    if rc == 0 and out.strip():
        return True
    rc, out = _docker("images", "--format", "{{.Repository}}")
    return rc == 0 and any("napcat" in line for line in out.splitlines())

_lock = threading.Lock()
state: dict = {"stage": "idle", "pct": 0, "note": "", "version": ""}


def _set(stage: str, pct: int = 0, note: str = "") -> None:
    state.update(stage=stage, pct=pct, note=note)
    logger.info("qq deploy: %s %s %s", stage, pct, note[:80])


def deploy_status() -> dict:
    """给控制台的状态卡：装没装 / 跑没跑 / 部署进度。"""
    if protocol_mode() == "linux":
        ws_up = _port_up_at_conf("ONEBOT_WS_URL", "napcat", 3001)
        webui_up = _port_up_at_conf("NAPCAT_WEBUI_URL", "napcat", 6099)
        # WebUI 能连上就说明协议端容器已经起来了（容器里没有 docker CLI）
        installed = _linux_installed() or webui_up or ws_up
    else:
        installed = (DEPLOY_DIR / "NapCatWinBootMain.exe").exists()
        ws_up = _port_up(3001)
        webui_up = _port_up(6099)
    version = ""
    try:
        version = VERSION_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        pass
    return {
        "installed": installed,
        "mode": protocol_mode(),
        "version": version,
        "running_3001": ws_up,
        "running_6099": webui_up,
        "stage": state["stage"],
        "pct": state["pct"],
        "note": state["note"],
    }


def _port_up(port: int) -> bool:
    return _port_up_at("127.0.0.1", port)


def _port_up_at(host: str, port: int) -> bool:
    import socket

    try:
        s = socket.create_connection((host, port), timeout=1.5)
        s.close()
        return True
    except OSError:
        return False


def _port_up_at_conf(env_name: str, default_host: str, default_port: int) -> bool:
    """按环境变量里的 URL 探端口。容器里 127.0.0.1 探不到 napcat，必须用服务名。"""
    from urllib.parse import urlparse

    raw = (os.environ.get(env_name) or "").strip()
    host, port = default_host, default_port
    if raw:
        parsed = urlparse(raw if "://" in raw else f"ws://{raw}")
        host = parsed.hostname or host
        port = parsed.port or default_port
    return _port_up_at(host, port)


def latest_release() -> tuple[str, str, int]:
    """(tag, 直链, 字节数)。代理与直连都试。"""
    import httpx

    # 官方仓库的 releases 已清空（实测返回空数组，latest 404）。
    # 允许用 NAPCAT_ZIP_URL 指定任意可用来源：镜像、网盘直链、本地文件都行，
    # 不再依赖 GitHub API，部署能不能成取决于这个 URL 是否可达。
    override = os.environ.get("NAPCAT_ZIP_URL", "").strip()
    if override:
        return "custom", override, 0

    api = "https://api.github.com/repos/NapNeko/NapCatQQ/releases/latest"
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") \
        or "http://127.0.0.1:7897"
    last_err: Exception | None = None
    for client_kwargs in ({"proxy": proxy}, {}):
        try:
            headers = {}
            tok = os.environ.get("GITHUB_TOKEN", "").strip()
            if tok:
                headers["Authorization"] = f"Bearer {tok}"   # 共享 IP 未认证会 403 限流
            with httpx.Client(timeout=30, headers=headers, **client_kwargs) as c:  # type: ignore[arg-type]
                rel = c.get(api).json()
                if "tag_name" not in rel:                     # latest 不存在或限流：走 releases 直链
                    dl = "https://github.com/NapNeko/NapCatQQ/releases/latest/download/NapCat.Shell.zip"
                    head = c.head(dl, follow_redirects=True)
                    size = int(head.headers.get("content-length") or 0)
                    return "latest", dl, size
                tag = rel["tag_name"]
                asset = next(a for a in rel["assets"] if a["name"] == "NapCat.Shell.zip")
                return tag, asset["browser_download_url"], asset["size"]
        except Exception as e:  # noqa: BLE001
            last_err = e
    raise RuntimeError(f"拿不到最新版本信息：{type(last_err).__name__}: {last_err}")


def deploy() -> str:
    """启动后台部署线程。返回给前端的提示。"""
    if protocol_mode() == "linux":
        if _port_up(3001) or _port_up(6099):
            return "OK Linux 下协议端由容器提供且已在运行，无需重复部署。"
        return ("Linux 下协议端由容器提供，不需要下载 Windows 注入包。"
                "请在部署机执行：docker compose -f docs/napcat-compose.yaml up -d napcat")
    busy_stages = ("checking", "downloading", "extracting")
    if _lock.locked() or state.get("stage") in busy_stages:
        return "部署已在进行中（看进度条）。"
    threading.Thread(target=_deploy_worker, daemon=True).start()
    return "部署已开始——进度条见下方，完成后点「启动协议端」。"


def _extract_with_retry(zip_path: Path, dest: Path, tries: int = 5) -> int:
    """打开并解压；Windows 上杀软可能短暂锁住新文件，小退避重试。"""
    last: Exception | None = None
    for i in range(tries):
        try:
            with zipfile.ZipFile(zip_path) as zf:
                n = 0
                for info in zf.infolist():
                    if info.filename.startswith("config/"):
                        continue  # 用户配置与登录凭据不覆盖
                    zf.extract(info, dest)
                    n += 1
            return n
        except PermissionError as e:
            last = e
            time.sleep(0.5 * (i + 1))
    raise last if last else RuntimeError("extract failed")


def _deploy_worker() -> None:
    from core.napcat_fetch import strict_download

    with _lock:
        try:
            _set("checking", 1, "查询最新版本…")
            tag, url, size = latest_release()
            _set("downloading", 2, f"下载 {tag}（{size // 1048576} MB）…")

            def progress(done: int) -> None:
                _set("downloading", max(2, min(90, int(done * 88 / size))),
                     f"下载 {tag}… {done * 100 // size}%")

            tmp = DEPLOY_DIR / "_shell.zip"
            tmp.parent.mkdir(parents=True, exist_ok=True)
            strict_download(url, size, str(tmp), jobs=6, progress=progress, cwd=str(DEPLOY_DIR))
            _set("extracting", 92, "校验并解压（保留已有配置）…")
            n = _extract_with_retry(tmp, DEPLOY_DIR)
            VERSION_FILE.write_text(tag, encoding="utf-8")
            tmp.unlink(missing_ok=True)
            _set("done", 100, f"OK 已部署 {tag}（{n} 文件）——点「启动协议端」")
            logger.info("qq deploy done: %s (%d files)", tag, n)
        except Exception as e:  # noqa: BLE001 - 失败要如实显示在前端
            _set("error", 0, f"部署失败：{type(e).__name__}: {str(e)[:140]}")
            logger.warning("qq deploy failed: %s", e)


_proc: "subprocess.Popen | None" = None


def status_card() -> dict:
    """控制台状态卡的完整数据：部署态 + 进程 + 守护。给 API 与测试共用。"""
    st = deploy_status()
    st.update({"pid": proc_pid(), "alive": proc_alive(), "watchdog": _watchdog_status()})
    return st


def _watchdog_status() -> dict:
    from core import qq_watchdog

    return qq_watchdog.status()


def proc_pid() -> int | None:
    """协议端进程号；没起或已退出返回 None。"""
    if _proc is None:
        return None
    poll = getattr(_proc, "poll", None)
    if poll is None:          # 测试替身不一定带 poll
        return None
    return getattr(_proc, "pid", None) if poll() is None else None


def proc_alive() -> bool:
    """协议端是否还在跑。给状态卡与看门狗共用，不依赖 state 字段猜测。"""
    if _proc is None:
        # Linux：协议端在容器里，没有子进程句柄，只能以 OneBot WS 端口为准
        return protocol_mode() == "linux" and _port_up_at_conf("ONEBOT_WS_URL", "napcat", 3001)
    poll = getattr(_proc, "poll", None)
    return poll is not None and poll() is None


def protocol_stop(timeout: float = 5.0) -> str:
    """停止协议端：先 SIGTERM，超时再 kill。没有句柄时明确报"未运行"而不是假装成功。"""
    global _proc
    if protocol_mode() == "linux" and _proc is None and \
            not (DEPLOY_DIR / "NapCatWinBootMain.exe").exists():
        if not proc_alive():
            return "X 协议端未在运行"
        rc, out = _docker("compose", "-f", str(COMPOSE_FILE), "stop", "napcat", timeout=90)
        if rc != 0:
            return f"X 停止 NapCat 容器失败：{out.strip()[:120]}"
        return "OK 协议端已停止（NapCat 容器）"
    if not proc_alive():
        _proc = None
        return "X 协议端未在运行"

    assert _proc is not None
    _proc.terminate()
    try:
        _proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _proc.kill()
        _proc.wait(timeout=timeout)
    _proc = None
    return "OK 协议端已停止"


def protocol_start(qq: str) -> str:
    """后台启动协议端。Windows 走注入脚本；Linux 走 NapCat 容器。"""
    exe = DEPLOY_DIR / "NapCatWinBootMain.exe"
    if not exe.exists() and protocol_mode() == "linux":
        return _linux_protocol_start()
    if not exe.exists():
        return "X 协议端还没部署——先点「一键部署」。"
    script = ROOT / "scripts" / "napcat_local.py"
    if not script.exists():
        return "X 缺少 scripts/napcat_local.py"
    log_path = ROOT / ".local" / "logs" / "napcat-start.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)   # CI 里没有 .local/logs，缺目录会直接开不了
    log_fh = open(log_path, "ab")
    global _proc
    _proc = subprocess.Popen(
        [sys.executable, str(script), "start", "--qq", qq],
        cwd=str(ROOT), stdout=log_fh, stderr=log_fh,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:  # 启动即接管：掉线由 watchdog 自动重启，失败不影响本次启动
        from core import qq_watchdog

        qq_watchdog.start(qq)
    except Exception:  # noqa: BLE001
        logger.exception("qq watchdog start failed")
    return ("OK 协议端启动中（后台，约 2 分钟）。已登录过的号会自动登录；"
            "首次登录请回到「扫码登录」页扫码。")


def _linux_protocol_start() -> str:
    """Linux：确保 NapCat 容器在跑。容器已在 compose 网络里时 3001 会直接可用。"""
    if _port_up(3001):
        return "OK 协议端已在运行（NapCat 容器，OneBot WS 3001 就绪）"
    if not COMPOSE_FILE.exists():
        return "X 缺少 docs/napcat-compose.yaml"
    rc, out = _docker("compose", "-f", str(COMPOSE_FILE), "up", "-d", "napcat", timeout=180)
    if rc != 0:
        return f"X 启动 NapCat 容器失败：{out.strip()[:120]}"
    return "OK 已启动 NapCat 容器（首次登录请到控制台「扫码登录」扫码）"
