"""
STU Media Downloader — Python Backend
======================================
Flask + SQLAlchemy + aria2c + yt-dlp + ffmpeg + curl-cffi

Run (development):
    python backend/app.py

Run (production, recommended — threaded, PyInstaller-friendly):
    python backend/app.py --prod
"""

import os
import re
import sys
import json
import time
import shutil
import hashlib
import urllib.parse
import platform
import subprocess
import atexit
import threading
import socket
from pathlib import Path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from threading import Condition, Lock

from flask import Flask, request, jsonify, Response
from flask_cors import CORS

from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, or_, and_
from sqlalchemy.orm import declarative_base, sessionmaker

# Optional: curl-cffi for browser TLS impersonation (Cloudflare / bot-detection bypass)
try:
    from curl_cffi import requests as curl_requests  # noqa: F401
    CURL_CFFI_AVAILABLE = True
except ImportError:
    CURL_CFFI_AVAILABLE = False

# Optional: libtorrent Python bindings for native BitTorrent download engine
try:
    import libtorrent as lt
    LIBTORRENT_AVAILABLE = True
except ImportError:
    LIBTORRENT_AVAILABLE = False




# ============================================================
# 1. CONFIG & PATHS
# ============================================================

def _get_default_downloads_dir() -> Path:
    system_os = platform.system()
    if system_os == "Windows":
        # Try Windows registry for redirected / OneDrive Downloads folder
        try:
            import winreg
            sub_key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub_key) as key:
                for guid in ("{374DE290-123F-4565-9164-39C4925E467B}", "{7D83EE9B-2244-4E70-B1F5-5393042AF1E4}", "Downloads"):
                    try:
                        val, _ = winreg.QueryValueEx(key, guid)
                        expanded = os.path.expandvars(str(val))
                        if os.path.exists(expanded):
                            return Path(expanded)
                    except (FileNotFoundError, OSError):
                        pass
        except Exception:
            pass

        userprofile = os.environ.get("USERPROFILE")
        if userprofile:
            p = Path(userprofile) / "Downloads"
            if p.exists():
                return p

    return Path.home() / "Downloads"


def _get_configured_dir(env_var: str, default_path: Path, fallback_local: Path) -> Path:
    custom = os.environ.get(env_var)
    target = Path(custom) if custom else default_path
    try:
        target.mkdir(parents=True, exist_ok=True)
        test_file = target / ".write_test"
        test_file.touch()
        test_file.unlink()
        return target
    except (OSError, PermissionError):
        fallback_local.mkdir(parents=True, exist_ok=True)
        return fallback_local


APP_DIR = _get_configured_dir(
    "STU_DOWNLOADER_DIR",
    Path.home() / ".studownloader" if (Path.home() / ".studownloader").exists() or not (Path.home() / ".smartdownloader").exists() else Path.home() / ".smartdownloader",
    Path(__file__).parent / ".studownloader"
)

DOWNLOADS_DIR = _get_configured_dir(
    "DOWNLOADS_DIR",
    _get_default_downloads_dir(),
    Path(__file__).parent / "Downloads"
)

DB_PATH = APP_DIR / "history.db"
SETTINGS_FILE = APP_DIR / "settings.json"

DEFAULT_SETTINGS = {
    "max_concurrent_downloads": 3,
    "default_connections": 16,
    "default_format": "mp4",
    "default_quality": "best",
    "download_dir": "",
    "server_port": 5000,
    "overlay_badge_enabled": True,
    "overlay_badge_opacity": 90,
    "overlay_badge_style": "full",
    "overlay_badge_mode": "direct",
    "hls_detection_enabled": True,
    "site_rules": [],
}

def load_settings():
    if SETTINGS_FILE.exists():
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                return {**DEFAULT_SETTINGS, **json.load(f)}
        except Exception:
            pass
    return dict(DEFAULT_SETTINGS)

def save_settings_to_file(new_settings):
    current = load_settings()
    current.update(new_settings)
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(current, f, indent=2)
    except Exception as e:
        print(f"[Settings Error] {e}", file=sys.stderr)
    return current

current_settings = load_settings()

# If custom download_dir was configured in settings, apply it (ignore temporary test paths)
if current_settings.get("download_dir"):
    try:
        raw_dir = str(current_settings["download_dir"]).strip()
        if raw_dir and "/tmp/pytest" not in raw_dir and "pytest-of-" not in raw_dir:
            _custom_p = Path(raw_dir).expanduser().resolve()
            _custom_p.mkdir(parents=True, exist_ok=True)
            DOWNLOADS_DIR = _custom_p
    except Exception as _e:
        print(f"[Notice] Using default DOWNLOADS_DIR: {DOWNLOADS_DIR}", file=sys.stderr)


ytdlp_update_state = {
    "checked_at": None,
    "version": "unknown",
    "updated": False,
    "message": "Not checked yet",
    "has_notification": False,
    "status": "pending"
}

ALLOWED_ORIGIN = os.environ.get("EXTENSION_ORIGIN", "*")


def find_available_port(preferred_port=5000):
    """Return preferred_port if free, otherwise the next free port up to 5010."""
    try:
        preferred_port = int(preferred_port)
    except (TypeError, ValueError):
        preferred_port = 5000
    preferred_port = max(1024, min(preferred_port, 65535))

    for port in range(preferred_port, min(preferred_port + 11, 65536)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.2)
            if sock.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise RuntimeError("No available local server port found between 5000 and 5010.")


# ============================================================
# 2. FLASK APP + CORS
# ============================================================

app = Flask(__name__)
if ALLOWED_ORIGIN == "*":
    CORS(app, resources={r"/*": {"origins": "*"}})
else:
    CORS(app, origins=[ALLOWED_ORIGIN])

APP_VERSION = "1.2.2"
APP_GITHUB_REPO = "suneththivanka128/STU_Media_Downloader"
SERVER_PORT = 5000


def is_dev_mode() -> bool:
    """Return True if running in development mode (disables auto-updates/notifications)."""
    if "IS_DEV_MODE" in app.config:
        return bool(app.config["IS_DEV_MODE"])
    if "--dev" in sys.argv or os.environ.get("STU_DEV_MODE") == "1":
        return True
    current_dir = Path(__file__).resolve().parent
    if (current_dir / ".dev").exists() or (current_dir.parent / ".dev").exists():
        return True
    if "--prod" not in sys.argv and not os.environ.get("PYTEST_CURRENT_TEST"):
        return True
    return False


# ============================================================
# 3. SQLALCHEMY SETUP
# ============================================================

Base = declarative_base()
engine = create_engine(f"sqlite:///{DB_PATH}", echo=False, future=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class DownloadHistory(Base):
    __tablename__ = "download_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String, nullable=False)
    source_url = Column(String, nullable=False)
    thumbnail_url = Column(String, nullable=True)
    file_path = Column(String, nullable=False)
    file_format = Column(String, nullable=False)   # MP4, MP3, MKV...
    quality = Column(String, nullable=True)         # 1080p, 720p...
    file_size_mb = Column(Float, nullable=True)
    status = Column(String, nullable=False)         # Completed / Failed / Cancelled
    error_message = Column(String, nullable=True)
    downloaded_at = Column(DateTime, default=datetime.now, index=True)

    def to_dict(self):
        return {
            "id": self.id,
            "title": self.title,
            "source_url": self.source_url,
            "thumbnail_url": self.thumbnail_url,
            "file_path": self.file_path,
            "file_format": self.file_format,
            "quality": self.quality,
            "file_size_mb": self.file_size_mb,
            "status": self.status,
            "error_message": self.error_message,
            "downloaded_at": self.downloaded_at.strftime("%Y-%m-%d %H:%M:%S") if self.downloaded_at else None,
        }


def init_db():
    Base.metadata.create_all(engine)


def write_history_entry(title, source_url, thumbnail_url, file_path,
                         file_format, quality, file_size_mb,
                         status, error_message=None):
    session = SessionLocal()
    try:
        entry = DownloadHistory(
            title=title or "Unknown Media",
            source_url=source_url,
            thumbnail_url=thumbnail_url,
            file_path=file_path or "",
            file_format=file_format or "mp4",
            quality=quality or "best",
            file_size_mb=file_size_mb or 0.0,
            status=status,
            error_message=error_message,
            downloaded_at=datetime.now(),
        )
        session.add(entry)
        session.commit()
    except Exception as e:
        session.rollback()
        print(f"[History DB Error] {e}", file=sys.stderr)
    finally:
        session.close()


# ============================================================
# 4. TOOL DETECTION (Self-Healing Engine)
# ============================================================

LOCAL_BIN_DIR = Path(__file__).parent / "bin"
LOCAL_BIN_DIR.mkdir(exist_ok=True)
if str(LOCAL_BIN_DIR) not in os.environ.get("PATH", ""):
    os.environ["PATH"] = f"{LOCAL_BIN_DIR}{os.pathsep}{os.environ.get('PATH', '')}"

PID_FILE = Path(__file__).parent / ".server.pid"


def _write_pid_file():
    try:
        PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    except Exception:
        pass


def _remove_pid_file():
    try:
        if PID_FILE.exists():
            PID_FILE.unlink()
    except Exception:
        pass


atexit.register(_remove_pid_file)

TOOL_DOWNLOAD_URLS = {
    "yt-dlp": {
        "Windows": {"url": "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe", "archive_type": "raw", "sha256": None},
        "Darwin":  {"url": "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_macos", "archive_type": "raw", "sha256": None},
        "Linux":   {"url": "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp", "archive_type": "raw", "sha256": None},
    },
    "aria2c": {
        "Windows": {
            "url": "https://github.com/aria2/aria2/releases/download/release-1.37.0/aria2-1.37.0-win-64bit-build1.zip",
            "archive_type": "zip",
            "inner_path": "aria2c.exe",
            "sha256": None,
        },
        "Linux": {
            "url": "https://github.com/dmesg00/aria2-static-builds/releases/download/v1.37.0/aria2-1.37.0-linux-gnu-64bit-build1.tar.bz2",
            "archive_type": "tar.bz2",
            "inner_path": "aria2c",
            "sha256": "80c0a04aabaedf1f3cf8ec77861547823b7ecc317fb61220b06c28edf97bb964",
        },
        "Darwin": {
            "url": "https://github.com/aria2/aria2/releases/download/release-1.37.0/aria2-1.37.0-osx-darwin.tar.bz2",
            "archive_type": "tar.bz2",
            "inner_path": "aria2c",
            "sha256": None,
        },
    },
    "ffmpeg": {
        "Windows": {
            "url": "https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip",
            "archive_type": "zip",
            "inner_path": "bin/ffmpeg.exe",
            "sha256": None,
        },
        "Linux": {
            "url": "https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-linux64-gpl.tar.xz",
            "archive_type": "tar.xz",
            "inner_path": "bin/ffmpeg",
            "sha256": None,
        },
        "Darwin": {
            "url": "https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-macos64-gpl.zip",
            "archive_type": "zip",
            "inner_path": "bin/ffmpeg",
            "sha256": None,
        },
    },
}

_tool_path_cache = {}


def _sha256_of_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def _verify_checksum(file_path, expected_sha256, label: str):
    if expected_sha256 is None:
        return
    actual = _sha256_of_file(file_path)
    if actual.lower() != expected_sha256.lower():
        if os.path.exists(file_path):
            os.remove(file_path)
        raise RuntimeError(
            f"Checksum mismatch for {label}! Expected {expected_sha256}, got {actual}."
        )


def get_tool_path(tool_name: str) -> str:
    if tool_name in _tool_path_cache:
        cached = _tool_path_cache[tool_name]
        if os.path.exists(cached):
            return cached

    venv_bin = Path(sys.executable).parent / (tool_name + (".exe" if platform.system() == "Windows" else ""))
    if venv_bin.exists():
        _tool_path_cache[tool_name] = str(venv_bin)
        return str(venv_bin)

    system_path = shutil.which(tool_name)
    if system_path:
        _tool_path_cache[tool_name] = system_path
        return system_path

    local_name = tool_name + (".exe" if platform.system() == "Windows" else "")
    local_path = LOCAL_BIN_DIR / local_name
    if local_path.exists():
        _tool_path_cache[tool_name] = str(local_path)
        return str(local_path)

    downloaded_path = _download_tool(tool_name)
    _tool_path_cache[tool_name] = downloaded_path
    return downloaded_path


def ytdlp_impersonate_flags() -> list:
    """Return yt-dlp flags to impersonate a real browser using curl-cffi.

    When curl-cffi is installed, yt-dlp can send requests with a genuine
    browser TLS fingerprint (JA3/HTTP2), which bypasses Cloudflare and
    similar bot-detection mechanisms automatically.

    Returns an empty list when curl-cffi is not installed (graceful fallback).
    """
    if CURL_CFFI_AVAILABLE:
        return ["--impersonate", "chrome"]
    return []



def _download_tool(tool_name: str) -> str:
    import urllib.request
    import zipfile
    import tarfile
    import tempfile

    LOCAL_BIN_DIR.mkdir(exist_ok=True)
    system_os = platform.system()
    config = TOOL_DOWNLOAD_URLS.get(tool_name, {}).get(system_os)
    if not config:
        raise RuntimeError(
            f"{tool_name} auto-download not configured for {system_os}. "
            f"Please ensure {tool_name} is installed and available in PATH."
        )

    url = config["url"]
    archive_type = config.get("archive_type", "raw")
    expected_sha256 = config.get("sha256")
    local_name = tool_name + (".exe" if system_os == "Windows" else "")
    dest = LOCAL_BIN_DIR / local_name

    print(f"[Self-Healing] Downloading missing tool: {tool_name} ...")

    if archive_type == "raw":
        tmp_path = str(dest) + ".download"
        urllib.request.urlretrieve(url, tmp_path)
        _verify_checksum(tmp_path, expected_sha256, tool_name)
        shutil.move(tmp_path, dest)
    elif archive_type == "zip":
        with tempfile.NamedTemporaryFile(delete=False, suffix=".zip") as tmp:
            urllib.request.urlretrieve(url, tmp.name)
            tmp_zip_path = tmp.name
        try:
            _verify_checksum(tmp_zip_path, expected_sha256, f"{tool_name} (archive)")
            inner_path = config.get("inner_path")
            with zipfile.ZipFile(tmp_zip_path) as zf:
                target_info = None
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    normalized = info.filename.replace("\\", "/")
                    if inner_path and (normalized == inner_path or normalized.endswith("/" + inner_path)):
                        target_info = info
                        break
                    elif os.path.basename(normalized) == local_name:
                        target_info = info
                        break
                if not target_info:
                    raise RuntimeError(f"Could not find {tool_name} inside downloaded zip archive")
                with zf.open(target_info) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
        finally:
            if os.path.exists(tmp_zip_path):
                os.remove(tmp_zip_path)
    elif archive_type.startswith("tar"):
        with tempfile.NamedTemporaryFile(delete=False, suffix=".tar") as tmp:
            urllib.request.urlretrieve(url, tmp.name)
            tmp_tar_path = tmp.name
        try:
            _verify_checksum(tmp_tar_path, expected_sha256, f"{tool_name} (archive)")
            inner_path = config.get("inner_path")
            with tarfile.open(tmp_tar_path, "r:*") as tf:
                target_member = None
                for member in tf.getmembers():
                    if not member.isfile():
                        continue
                    normalized = member.name.replace("\\", "/")
                    if inner_path and (normalized == inner_path or normalized.endswith("/" + inner_path)):
                        target_member = member
                        break
                    elif os.path.basename(normalized) == local_name:
                        target_member = member
                        break
                if not target_member:
                    raise RuntimeError(f"Could not find {tool_name} inside downloaded tar archive")
                f = tf.extractfile(target_member)
                if f:
                    with open(dest, "wb") as out:
                        shutil.copyfileobj(f, out)
        finally:
            if os.path.exists(tmp_tar_path):
                os.remove(tmp_tar_path)
    else:
        raise RuntimeError(f"Unsupported archive_type '{archive_type}' for {tool_name}")

    if system_os != "Windows":
        os.chmod(dest, 0o755)
    return str(dest)


# ============================================================
# 5. CONCURRENT DOWNLOAD QUEUE & DYNAMIC CONCURRENCY
# ============================================================

MAX_WORKERS = 10
executor = ThreadPoolExecutor(max_workers=MAX_WORKERS)


class DownloadConcurrencyLimiter:
    def __init__(self, limit: int):
        self._condition = Condition()
        self._limit = self._normalize_limit(limit)
        self._active = 0

    @staticmethod
    def _normalize_limit(limit: int) -> int:
        return max(1, min(MAX_WORKERS, int(limit)))

    def set_limit(self, limit: int):
        with self._condition:
            self._limit = self._normalize_limit(limit)
            self._condition.notify_all()

    def acquire(self, timeout=None) -> bool:
        with self._condition:
            if not self._condition.wait_for(lambda: self._active < self._limit, timeout):
                return False
            self._active += 1
            return True

    def release(self):
        with self._condition:
            if self._active == 0:
                raise ValueError("release called without a matching acquire")
            self._active -= 1
            self._condition.notify_all()


download_limiter = DownloadConcurrencyLimiter(
    current_settings.get("max_concurrent_downloads", 3)
)

def update_concurrency_limit(new_limit: int):
    download_limiter.set_limit(new_limit)

active_downloads = {}
active_downloads_lock = Lock()
TERMINAL_DOWNLOAD_STATUSES = {"completed", "failed", "cancelled"}
MAX_RETAINED_FINISHED_DOWNLOADS = 100
_finished_downloads = {}

active_processes = {}
active_processes_lock = Lock()

_queue_order = []
_queue_lock = Lock()

# Progress Regex patterns
YTDLP_PROGRESS_RE = re.compile(
    r"\[download\]\s+(?P<percent>\d+(\.\d+)?)%\s+of\s+~?(?P<size>[\d\.]+\s*\w+)?\s+at\s+(?P<speed>[\d\.]+\s*\w+/s).*?ETA\s+(?P<eta>[\d:]+)",
    re.IGNORECASE
)
ARIA2_PROGRESS_RE = re.compile(
    r"\[#\w+\s+(?P<size>[\d\.]+\w+/[\d\.]+\w+)(?:\((?P<percent>\d+(?:\.\d+)?)%\))?\s+.*?DL:(?P<speed>[^\s\]]+)(\s+ETA:(?P<eta>[^\s\]]+))?\]",
    re.IGNORECASE
)
GENERIC_PROGRESS_RE = re.compile(
    r"(?P<percent>\d+(\.\d+)?)%.*?at\s+(?P<speed>[\d\.]+\s*\w+/s).*?ETA\s+(?P<eta>[\d:]+)",
    re.IGNORECASE
)

PARTIAL_FILE_EXTENSIONS = (".part", ".ytdl", ".aria2", ".temp", ".tmp")


def _update_progress(task_id, **kwargs):
    with active_downloads_lock:
        active_downloads.setdefault(task_id, {})
        active_downloads[task_id].update(kwargs)
        if active_downloads[task_id].get("status") in TERMINAL_DOWNLOAD_STATUSES:
            _finished_downloads.setdefault(task_id, time.monotonic())
            while len(_finished_downloads) > MAX_RETAINED_FINISHED_DOWNLOADS:
                oldest_id = min(_finished_downloads, key=_finished_downloads.get)
                _finished_downloads.pop(oldest_id, None)
                active_downloads.pop(oldest_id, None)
        else:
            _finished_downloads.pop(task_id, None)


def _enqueue(task_id):
    with _queue_lock:
        _queue_order.append(task_id)
    _refresh_queue_positions()


def _dequeue(task_id):
    with _queue_lock:
        if task_id in _queue_order:
            _queue_order.remove(task_id)
    _refresh_queue_positions()


def _refresh_queue_positions():
    with _queue_lock:
        snapshot = list(_queue_order)
    for i, tid in enumerate(snapshot):
        _update_progress(tid, queue_position=i + 1)


def _cleanup_partial_files(started_after: float):
    removed = []
    try:
        for entry in os.scandir(DOWNLOADS_DIR):
            if not entry.is_file():
                continue
            if not entry.name.endswith(PARTIAL_FILE_EXTENSIONS):
                continue
            try:
                if entry.stat().st_mtime >= started_after:
                    os.remove(entry.path)
                    removed.append(entry.name)
            except OSError:
                continue
    except Exception:
        pass
    if removed:
        print(f"[Cleanup] Removed {len(removed)} partial file(s): {removed}")


def _safe_download_name(value: str, fallback: str = "Media") -> str:
    safe = re.sub(r'[<>:"/\\|?*]', "_", str(value or "").strip())
    safe = re.sub(r"[\x00-\x1f]", "_", safe)
    safe = re.sub(r"\s+", " ", safe).strip(" .")
    safe = re.sub(r"_+", "_", safe)
    return (safe or fallback).strip()[:80]


def derive_hls_download_name(url: str, custom_title: str = "", task_id: str = "") -> str:
    generic_titles = {"", "hls stream", "hls stream (m3u8)", "video stream", "dash stream"}
    title = str(custom_title or "").strip()

    if title.lower() in generic_titles:
        title = ""

    if not title:
        try:
            parsed = urllib.parse.urlparse(url)
            path_stem = Path(urllib.parse.unquote(parsed.path)).stem
            path_stem = _safe_download_name(path_stem, "")
            host = _safe_download_name(parsed.hostname or "", "")
            generic_stems = {"", "index", "master", "playlist", "video", "manifest"}
            if path_stem and path_stem.lower() not in generic_stems:
                title = path_stem
            elif host:
                title = f"{host}_{path_stem}" if path_stem else host
        except Exception:
            title = ""

    title = _safe_download_name(title, "HLS_Stream")
    unique_source = f"{url}|{task_id}|{time.time_ns()}"
    unique_suffix = hashlib.sha1(unique_source.encode("utf-8")).hexdigest()[:8]
    return f"{title}_{unique_suffix}"


def run_download_task(task_id, url, output_format, quality, connections, custom_title=None, thumbnail_url=None, referer=None, use_aria2=None):
    # Wait for concurrency slot
    acquired = download_limiter.acquire(timeout=None)
    
    try:
        _dequeue(task_id)

        with active_downloads_lock:
            if active_downloads.get(task_id, {}).get("status") == "cancelled":
                return

        try:
            yt_dlp_path = get_tool_path("yt-dlp")
        except Exception as e:
            _update_progress(task_id, status="failed", error=f"yt-dlp not available: {e}")
            write_history_entry(
                title=custom_title or url, source_url=url, thumbnail_url=thumbnail_url,
                file_path="", file_format=output_format, quality=quality,
                file_size_mb=0, status="Failed", error_message=str(e),
            )
            return

        # Build a collision-free output name for HLS/M3U8/DASH/TS streams.
        # Prefer a useful title or URL basename/master name, then append a
        # short hash so repeated downloads of the same stream do not collide.
        _is_hls_url = (
            ".m3u8" in url.lower() or
            ".mpd" in url.lower() or
            "/hls/" in url.lower() or
            "/dash/" in url.lower() or
            ".ts" in url.lower()
        )
        _is_hls_generic = (
            not custom_title or
            custom_title.strip().lower() in ("hls stream", "hls stream (m3u8)", "")
        )
        if _is_hls_url:
            hls_name = derive_hls_download_name(url, "" if _is_hls_generic else custom_title, task_id)
            output_template = str(DOWNLOADS_DIR / f"{hls_name}.%(ext)s")
            display_name = hls_name
        else:
            output_template = str(DOWNLOADS_DIR / "%(title).80s.%(ext)s")
            display_name = custom_title or "Media File"

        cmd = [
            yt_dlp_path, url,
            "-o", output_template,
            "--no-mtime",
            "--trim-filenames", "60",
            "--concurrent-fragments", str(connections),
            *ytdlp_impersonate_flags(),
        ]

        # Inject --referer when the caller provides a page URL (unlocks HLS/M3U8 streams
        # on sites that validate the Referer header, e.g. yt-dlp --referer "https://site.com/" <url>)
        if referer and isinstance(referer, str) and referer.startswith(("http://", "https://")):
            cmd.extend(["--referer", referer])
        elif ".m3u8" in url.lower():
            try:
                parsed_u = urllib.parse.urlparse(url)
                netloc_parts = parsed_u.netloc.split(".")
                if len(netloc_parts) >= 2:
                    parent_domain = ".".join(netloc_parts[-2:])
                    cmd.extend(["--referer", f"{parsed_u.scheme}://{parent_domain}/"])
            except Exception:
                pass

        if use_aria2:
            try:
                aria2c_path = get_tool_path("aria2c")
                cmd.extend([
                    "--external-downloader", aria2c_path,
                    "--external-downloader-args",
                    f"-x{connections} -s{connections} -k1M --allow-overwrite=true",
                ])
            except Exception as exc:
                print(f"[aria2c] Per-site acceleration unavailable: {exc}")

        if output_format.lower() in ("mp3", "m4a", "wav", "flac", "aac", "opus"):
            cmd.extend(["-x", "--audio-format", output_format.lower()])
            if quality == "best":
                cmd.extend(["--audio-quality", "0"])
        else:
            clean_q = str(quality).strip().lower()
            if clean_q == "best" or not clean_q:
                cmd.extend(["-f", "bestvideo+bestaudio/best"])
            elif clean_q.endswith("p") and clean_q[:-1].isdigit():
                h = int(clean_q[:-1])
                cmd.extend(["-f", f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best"])
            elif clean_q.isdigit():
                h = int(clean_q)
                cmd.extend(["-f", f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best"])
            else:
                cmd.extend(["-f", f"bestvideo+{clean_q}/best[format_id={clean_q}]/{clean_q}/best"])

            if output_format and output_format.lower() != "auto":
                cmd.extend(["--merge-output-format", output_format.lower()])

        started_at = time.time()
        _update_progress(
            task_id,
            status="downloading",
            percent=0,
            speed="0 KiB/s",
            size="--",
            eta="--",
            title=display_name,
            thumbnail_url=thumbnail_url
        )

        final_title, final_path, final_size = display_name, "", 0.0
        process = None
        error_output_lines = []

        try:
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                universal_newlines=True
            )

            with active_processes_lock:
                active_processes[task_id] = process

            for line in process.stdout:
                line_str = line.strip()

                if "ERROR:" in line_str or "error:" in line_str:
                    error_output_lines.append(line_str)

                match = YTDLP_PROGRESS_RE.search(line_str) or ARIA2_PROGRESS_RE.search(line_str) or GENERIC_PROGRESS_RE.search(line_str)
                if match:
                    groups = match.groupdict()
                    pct = float(groups.get("percent") or 0)
                    spd = groups.get("speed") or "0 KiB/s"
                    eta_val = groups.get("eta") or "--"
                    size_val = groups.get("size") or ""
                    _update_progress(task_id, percent=pct, speed=spd, eta=eta_val, size=size_val)

                if "Destination:" in line_str:
                    final_path = line_str.split("Destination:")[-1].strip()
                elif "[Merger] Merging formats into" in line_str:
                    parts = line_str.split('"')
                    if len(parts) >= 2:
                        final_path = parts[1]
                elif "has already been downloaded" in line_str:
                    parts = line_str.split("[download]")[-1].split("has already been downloaded")[0].strip()
                    if parts:
                        final_path = parts

            process.wait()

            with active_processes_lock:
                active_processes.pop(task_id, None)

            with active_downloads_lock:
                if active_downloads.get(task_id, {}).get("status") == "cancelled":
                    _cleanup_partial_files(started_after=started_at)
                    write_history_entry(
                        title=final_title, source_url=url, thumbnail_url=thumbnail_url,
                        file_path="", file_format=output_format, quality=quality,
                        file_size_mb=0, status="Cancelled", error_message="Cancelled by user"
                    )
                    return

            # If final_path was not captured from stdout or does not exist, scan DOWNLOADS_DIR for the newest file
            if not final_path or not os.path.exists(final_path):
                newest_file = None
                newest_mtime = started_at - 1
                try:
                    for entry in os.scandir(DOWNLOADS_DIR):
                        if entry.is_file() and not entry.name.endswith(PARTIAL_FILE_EXTENSIONS):
                            try:
                                st = entry.stat()
                                if st.st_mtime >= newest_mtime and st.st_size > 0:
                                    newest_mtime = st.st_mtime
                                    newest_file = entry.path
                            except OSError:
                                pass
                except Exception:
                    pass
                if newest_file:
                    final_path = newest_file

            file_saved_successfully = bool(
                final_path and os.path.exists(final_path) and os.path.isfile(final_path) and os.path.getsize(final_path) > 0
            )

            if process.returncode == 0 or file_saved_successfully:
                if final_path and os.path.exists(final_path) and os.path.isfile(final_path):
                    final_size = round(os.path.getsize(final_path) / (1024 * 1024), 2)
                    final_title = Path(final_path).stem
                else:
                    final_path = str(DOWNLOADS_DIR)

                _update_progress(
                    task_id,
                    status="completed",
                    percent=100,
                    speed="Completed",
                    size=f"{final_size} MB",
                    eta="00:00",
                    title=final_title,
                    file_path=final_path
                )
                write_history_entry(
                    title=final_title, source_url=url, thumbnail_url=thumbnail_url,
                    file_path=final_path, file_format=output_format,
                    quality=quality, file_size_mb=final_size, status="Completed",
                )
            else:
                err_msg = " | ".join(error_output_lines[-2:]) if error_output_lines else f"Process exited with error code {process.returncode}"
                raise RuntimeError(err_msg)

        except Exception as e:
            with active_processes_lock:
                proc = active_processes.pop(task_id, None)
                if proc and proc.poll() is None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=3)
                    except Exception:
                        proc.kill()

            _cleanup_partial_files(started_after=started_at)
            _update_progress(task_id, status="failed", error=str(e))
            write_history_entry(
                title=final_title, source_url=url, thumbnail_url=thumbnail_url,
                file_path="", file_format=output_format, quality=quality,
                file_size_mb=0, status="Failed", error_message=str(e),
            )
    finally:
        if acquired:
            download_limiter.release()


# ============================================================
# 6. API ENDPOINTS
# ============================================================

@app.route("/health", methods=["GET"])
def health():
    yt_dlp_bin = Path(sys.executable).parent.joinpath("yt-dlp")
    return jsonify({
        "status": "ok",
        "os": platform.system(),
        "app_version": APP_VERSION,
        "is_dev": is_dev_mode(),
        "server_port": SERVER_PORT,
        "tools": {
            "yt_dlp": bool(shutil.which("yt-dlp") or yt_dlp_bin.exists()),
            "aria2c": bool(shutil.which("aria2c")),
            "ffmpeg": bool(shutil.which("ffmpeg")),
            "curl_cffi": CURL_CFFI_AVAILABLE,
            "libtorrent": LIBTORRENT_AVAILABLE,
        },
        "ytdlp_update": ytdlp_update_state,
    })


@app.route("/app-version", methods=["GET"])
def get_app_version():
    """Return current app version, dev mode status, and repository info."""
    dev = is_dev_mode()
    git_hash = None
    try:
        res = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=2)
        if res.returncode == 0:
            git_hash = res.stdout.strip()
    except Exception:
        pass

    return jsonify({
        "name": "STU Media Downloader",
        "version": APP_VERSION,
        "is_dev": dev,
        "git_hash": git_hash,
        "repo": APP_GITHUB_REPO
    })


@app.route("/check-app-update", methods=["POST", "GET"])
def check_app_update():
    """Check GitHub repository for newer releases/versions of STU Media Downloader."""
    if is_dev_mode():
        return jsonify({
            "is_dev": True,
            "update_available": False,
            "current_version": APP_VERSION,
            "message": "Development mode active — update checks are disabled."
        })

    import requests

    headers = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": f"STU-Media-Downloader/{APP_VERSION}"
    }

    # 1. First try GitHub Releases
    try:
        rel_resp = requests.get(
            f"https://api.github.com/repos/{APP_GITHUB_REPO}/releases/latest",
            headers=headers,
            timeout=8
        )
        if rel_resp.status_code == 200:
            rel_data = rel_resp.json()
            latest_tag = rel_data.get("tag_name", "").lstrip("v").strip()
            release_url = rel_data.get("html_url", f"https://github.com/{APP_GITHUB_REPO}/releases")
            release_notes = rel_data.get("body", "")

            def _parse_version(v_str):
                return [int(x) for x in re.findall(r"\d+", v_str)] or [0]

            is_newer = _parse_version(latest_tag) > _parse_version(APP_VERSION)
            return jsonify({
                "is_dev": False,
                "update_available": is_newer,
                "current_version": APP_VERSION,
                "latest_version": latest_tag,
                "release_url": release_url,
                "release_notes": release_notes,
                "message": f"New version v{latest_tag} is available!" if is_newer else f"STU Downloader is up to date (v{APP_VERSION})."
            })
    except Exception as e:
        print(f"⚠️ [Update Check] GitHub release check failed: {e}")

    # 2. Fallback to GitHub Commits (if releases aren't tagged yet)
    try:
        commit_resp = requests.get(
            f"https://api.github.com/repos/{APP_GITHUB_REPO}/commits/main",
            headers=headers,
            timeout=8
        )
        if commit_resp.status_code == 200:
            cdata = commit_resp.json()
            remote_sha = cdata.get("sha", "")[:7]
            commit_msg = cdata.get("commit", {}).get("message", "").split("\n")[0]

            local_sha = ""
            try:
                res = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=2)
                if res.returncode == 0:
                    local_sha = res.stdout.strip()
            except Exception:
                pass

            is_newer = bool(local_sha and remote_sha and local_sha != remote_sha)
            return jsonify({
                "is_dev": False,
                "update_available": is_newer,
                "current_version": APP_VERSION,
                "local_sha": local_sha,
                "latest_sha": remote_sha,
                "commit_message": commit_msg,
                "release_url": f"https://github.com/{APP_GITHUB_REPO}",
                "message": f"New updates available on GitHub ({remote_sha}): {commit_msg}" if is_newer else f"STU Downloader is up to date (v{APP_VERSION})."
            })
    except Exception as e:
        return jsonify({
            "is_dev": False,
            "update_available": False,
            "current_version": APP_VERSION,
            "error": str(e),
            "message": "Unable to connect to GitHub to check for updates."
        }), 502

    return jsonify({
        "is_dev": False,
        "update_available": False,
        "current_version": APP_VERSION,
        "message": f"STU Downloader is up to date (v{APP_VERSION})."
    })


@app.route("/apply-app-update", methods=["POST"])
def apply_app_update():
    """Safely pull latest updates if installed via git and not in dev mode."""
    if is_dev_mode():
        return jsonify({
            "success": False,
            "error": "Automatic update is disabled in Development Mode to protect local modifications."
        }), 403

    git_dir = Path(__file__).resolve().parent.parent / ".git"
    if not git_dir.exists():
        return jsonify({
            "success": False,
            "error": "Automatic update is only supported on git-cloned installations. Please download the latest release package."
        }), 400

    try:
        proc = subprocess.run(
            ["git", "pull", "--ff-only"],
            cwd=str(git_dir.parent),
            capture_output=True,
            text=True,
            timeout=30
        )
        if proc.returncode != 0:
            return jsonify({
                "success": False,
                "error": f"git pull failed: {proc.stderr or proc.stdout}"
            }), 500

        return jsonify({
            "success": True,
            "message": "Update successfully applied! Please restart the backend server."
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


@app.route("/check-updates", methods=["POST", "GET"])
def trigger_check_updates():
    state = check_and_update_ytdlp()
    return jsonify(state)


@app.route("/dismiss-update-notification", methods=["POST"])
def dismiss_update_notification():
    ytdlp_update_state["has_notification"] = False
    return jsonify({"success": True})


@app.route("/settings", methods=["GET", "POST"])
def settings_endpoint():
    global DOWNLOADS_DIR
    if request.method == "POST":
        data = request.get_json(force=True) or {}
        if "download_dir" in data:
            new_dir = str(data["download_dir"]).strip()
            if new_dir:
                try:
                    p = Path(new_dir).expanduser().resolve()
                    p.mkdir(parents=True, exist_ok=True)
                    DOWNLOADS_DIR = p
                    data["download_dir"] = str(DOWNLOADS_DIR)
                except Exception as e:
                    return jsonify({"error": f"Invalid download directory: {e}"}), 400
            else:
                DOWNLOADS_DIR = _get_configured_dir("DOWNLOADS_DIR", _get_default_downloads_dir(), Path(__file__).parent / "Downloads")
                data["download_dir"] = ""

        updated = save_settings_to_file(data)
        if "max_concurrent_downloads" in data:
            update_concurrency_limit(int(data["max_concurrent_downloads"]))
        return jsonify({"success": True, "settings": {**updated, "download_dir": str(DOWNLOADS_DIR)}})
    else:
        s = load_settings()
        s["download_dir"] = str(DOWNLOADS_DIR)
        return jsonify(s)


@app.route("/shutdown", methods=["POST"])
def shutdown_server():
    """Cleanly shut down the STU Media Downloader backend server."""
    with active_downloads_lock:
        running = [
            tid for tid, info in active_downloads.items()
            if info.get("status") in ("queued", "downloading")
        ]

    data = request.get_json(silent=True) or {}
    if running and not data.get("force"):
        return jsonify({
            "success": False,
            "error": "Active downloads in progress. Use force=True to terminate anyway.",
            "active_count": len(running),
        }), 409

    def _delayed_exit():
        time.sleep(0.4)
        _remove_pid_file()
        os._exit(0)

    # In test mode, don't kill the test process
    if not app.config.get("TESTING"):
        threading.Thread(target=_delayed_exit, daemon=True).start()

    return jsonify({
        "success": True,
        "message": "STU Media Downloader backend is shutting down."
    })


@app.route("/info", methods=["GET"])
def get_media_info():
    url = request.args.get("url")
    if not url:
        return jsonify({"error": "url parameter is required"}), 400

    referer = request.args.get("referer", "")

    try:
        yt_dlp_path = get_tool_path("yt-dlp")
        cmd_info = [
            yt_dlp_path, url,
            "-J",
            "--no-playlist",
            "--no-warnings",
            "--ignore-errors",
            *ytdlp_impersonate_flags(),
        ]

        # Pass Referer header for sites that restrict info extraction by origin
        if referer and referer.startswith(("http://", "https://")):
            cmd_info.extend(["--referer", referer])
        # Fall back to a generic user-agent when curl-cffi is not available
        if not CURL_CFFI_AVAILABLE:
            cmd_info += [
                "--user-agent",
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            ]
        res = subprocess.run(
            cmd_info,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30
        )

        stdout = res.stdout.strip()
        stderr = res.stderr.strip()

        if res.returncode != 0 or not stdout:
            err_msg = stderr or "yt-dlp returned no output."
            short_err = "\n".join(
                line for line in err_msg.splitlines()
                if len(line) < 400
            )
            return jsonify({
                "error": "Failed to extract media information",
                "details": short_err
            }), 400

        try:
            data = json.loads(stdout)
        except json.JSONDecodeError as jde:
            return jsonify({
                "error": "Could not parse yt-dlp response",
                "details": str(jde),
                "raw": stdout[:300]
            }), 400

        title = data.get("title") or "Unknown Title"
        thumbnail = data.get("thumbnail") or ""
        duration = data.get("duration_string") or str(data.get("duration") or "")
        uploader = data.get("uploader") or data.get("channel") or ""
        view_count = data.get("view_count")
        formats = []
        raw_formats = data.get("formats") or []
        qualities_seen = set()

        for f in raw_formats:
            h = f.get("height")
            if h and h not in qualities_seen and f.get("vcodec", "none") != "none":
                qualities_seen.add(h)
                formats.append({
                    "format_id": f.get("format_id"),
                    "resolution": f"{h}p",
                    "ext": f.get("ext", "mp4"),
                    "height": h,
                    "fps": f.get("fps"),
                })
        formats.sort(key=lambda x: x["height"], reverse=True)

        if not formats and data.get("height"):
            formats = [{"format_id": "best", "resolution": f"{data['height']}p",
                        "ext": data.get("ext", "mp4"), "height": data["height"]}]

        return jsonify({
            "title": title,
            "thumbnail": thumbnail,
            "duration": duration,
            "uploader": uploader,
            "view_count": view_count,
            "formats": formats,
            "url": url
        })

    except subprocess.TimeoutExpired:
        return jsonify({
            "error": "Request timed out",
            "details": "yt-dlp took longer than 30 seconds. Try again or check the URL."
        }), 408
    except Exception as e:
        return jsonify({
            "error": "Unexpected server error",
            "details": str(e)
        }), 500


@app.route("/download", methods=["POST"])
def start_download():
    data = request.get_json(force=True)
    url = data.get("url")
    if not url:
        return jsonify({"error": "url is required"}), 400

    task_id = str(int(time.time() * 1000))
    output_format = data.get("format", "mp4")
    quality = data.get("quality", "best")
    connections = int(data.get("connections", 16))
    title = data.get("title")
    thumbnail_url = data.get("thumbnail_url")
    referer = data.get("referer", "")  # page URL used as HTTP Referer header
    use_aria2 = bool(data.get("use_aria2", False))

    with active_downloads_lock:
        _finished_downloads.pop(task_id, None)
        active_downloads[task_id] = {
            "task_id": task_id,
            "status": "queued",
            "percent": 0,
            "speed": "0 KiB/s",
            "size": "--",
            "eta": "--",
            "title": title or url,
            "thumbnail_url": thumbnail_url,
            "url": url,
            "file_format": output_format,
            "quality": quality,
        }
    _enqueue(task_id)

    executor.submit(
        run_download_task, task_id, url, output_format, quality, connections, title, thumbnail_url, referer, use_aria2
    )

    with active_downloads_lock:
        position = active_downloads[task_id].get("queue_position", 1)

    return jsonify({
        "task_id": task_id,
        "status": "queued",
        "queue_position": position
    })


# ── Aria2c direct download (Torrent / FTP / HTTP) ─────────────────────────────
DEFAULT_BT_TRACKERS = (
    "udp://tracker.opentrackr.org:1337/announce,"
    "udp://open.mpkg.org:6969/announce,"
    "udp://open.stealth.si:80/announce,"
    "udp://tracker.openbittorrent.com:80/announce,"
    "udp://opentracker.i2p.rocks:6969/announce,"
    "udp://tracker.torrent.eu.org:451/announce,"
    "udp://open.demonii.com:1337/announce,"
    "udp://exodus.desync.com:6969/announce"
)

def _format_lt_speed(bytes_per_sec: float) -> str:
    if bytes_per_sec <= 0:
        return "0 B/s"
    units = ["B/s", "KiB/s", "MiB/s", "GiB/s", "TiB/s"]
    i = 0
    val = float(bytes_per_sec)
    while val >= 1024 and i < len(units) - 1:
        val /= 1024.0
        i += 1
    return f"{val:.1f} {units[i]}"


def _format_lt_bytes(b: float) -> str:
    if b <= 0:
        return "0B"
    units = ["B", "KiB", "MiB", "GiB", "TiB"]
    i = 0
    val = float(b)
    while val >= 1024 and i < len(units) - 1:
        val /= 1024.0
        i += 1
    return f"{val:.1f}{units[i]}"


def run_libtorrent_task(task_id: str, url: str, title: str, acquired_sem: bool = False):
    """
    BitTorrent download via native libtorrent Python bindings.
    If libtorrent fails or encounters an error, falls back seamlessly to run_aria2_task.
    """
    acquired = False
    if not acquired_sem:
        acquired = download_limiter.acquire(timeout=None)
    else:
        acquired = True

    try:
        _dequeue(task_id)
        with active_downloads_lock:
            if active_downloads.get(task_id, {}).get("status") == "cancelled":
                return

        if not LIBTORRENT_AVAILABLE:
            raise RuntimeError("libtorrent Python bindings module is not installed.")

        # Initialize libtorrent session
        try:
            ses = lt.session({'listen_interfaces': '0.0.0.0:6881'})
        except Exception:
            ses = lt.session()
            try:
                ses.listen_on(6881, 6891)
            except Exception:
                pass

        # Apply recommended torrent session settings
        try:
            settings = ses.get_settings()
            if isinstance(settings, dict):
                settings['enable_dht'] = True
                settings['enable_lsd'] = True
                settings['enable_upnp'] = True
                settings['enable_natpmp'] = True
                settings['active_downloads'] = 5
                ses.set_settings(settings)
        except Exception:
            pass

        try:
            ses.start_dht()
        except Exception:
            pass

        started_at = time.time()
        _update_progress(
            task_id, status="downloading",
            percent=0, speed="0 KiB/s", size="Connecting to BitTorrent peers...", eta="--",
            title=title, thumbnail_url=None,
        )

        handle = None
        torrent_temp_file = None

        if url.startswith("magnet:"):
            if hasattr(lt, "parse_magnet_uri"):
                params = lt.parse_magnet_uri(url)
                params.save_path = str(DOWNLOADS_DIR)
                handle = ses.add_torrent(params)
            else:
                params = {'url': url, 'save_path': str(DOWNLOADS_DIR)}
                handle = ses.add_torrent(params)
        elif url.startswith("http://") or url.startswith("https://"):
            resp = requests.get(url, timeout=25)
            resp.raise_for_status()
            torrent_temp_file = os.path.join(DOWNLOADS_DIR, f"temp_{task_id}.torrent")
            with open(torrent_temp_file, "wb") as f:
                f.write(resp.content)

            info = lt.torrent_info(torrent_temp_file)
            if hasattr(lt, "add_torrent_params"):
                params = lt.add_torrent_params()
                params.ti = info
                params.save_path = str(DOWNLOADS_DIR)
                handle = ses.add_torrent(params)
            else:
                handle = ses.add_torrent({'ti': info, 'save_path': str(DOWNLOADS_DIR)})
        elif os.path.exists(url):
            info = lt.torrent_info(url)
            if hasattr(lt, "add_torrent_params"):
                params = lt.add_torrent_params()
                params.ti = info
                params.save_path = str(DOWNLOADS_DIR)
                handle = ses.add_torrent(params)
            else:
                handle = ses.add_torrent({'ti': info, 'save_path': str(DOWNLOADS_DIR)})
        else:
            raise ValueError(f"Invalid torrent source link: {url}")

        if not handle or not handle.is_valid():
            raise RuntimeError("Failed to add torrent to libtorrent session.")

        metadata_timeout = 90  # seconds wait for metadata before fallback
        metadata_start = time.time()

        while True:
            with active_downloads_lock:
                if active_downloads.get(task_id, {}).get("status") == "cancelled":
                    try:
                        ses.remove_torrent(handle, getattr(lt.options, 'delete_files', 1))
                    except Exception:
                        pass
                    _cleanup_partial_files(started_at)
                    _update_progress(task_id, status="cancelled")
                    return

            s = handle.status()

            if s.is_seeding or s.state in (getattr(lt.torrent_status, 'seeding', 5), getattr(lt.torrent_status, 'finished', 4)):
                break

            has_meta = handle.has_metadata() if hasattr(handle, "has_metadata") else s.has_metadata

            if has_meta:
                tot_bytes = s.total_wanted if getattr(s, 'total_wanted', 0) > 0 else getattr(s, 'total_wanted_done', 0)
                if tot_bytes == 0:
                    try:
                        info = handle.get_torrent_info()
                        tot_bytes = info.total_size()
                    except Exception:
                        tot_bytes = 0

                dl_bytes = getattr(s, 'total_wanted_done', getattr(s, 'total_done', 0))
                pct = round(s.progress * 100.0, 1) if s.progress > 0 else 0.0

                spd_str = _format_lt_speed(s.download_rate)
                size_str = f"{_format_lt_bytes(dl_bytes)} / {_format_lt_bytes(tot_bytes)}" if tot_bytes > 0 else "Downloading torrent metadata..."

                eta_str = "--"
                if s.download_rate > 0 and tot_bytes > dl_bytes:
                    rem_sec = int((tot_bytes - dl_bytes) / s.download_rate)
                    m, sec = divmod(rem_sec, 60)
                    h, m = divmod(m, 60)
                    if h > 0:
                        eta_str = f"{h}h {m}m"
                    elif m > 0:
                        eta_str = f"{m}m {sec}s"
                    else:
                        eta_str = f"{sec}s"

                _update_progress(
                    task_id,
                    percent=pct,
                    speed=spd_str,
                    size=size_str,
                    eta=eta_str,
                )
            else:
                if time.time() - metadata_start > metadata_timeout:
                    raise TimeoutError("libtorrent metadata fetch timed out. Falling back to aria2c...")
                _update_progress(
                    task_id,
                    percent=0,
                    speed="0 KiB/s",
                    size="Connecting to BitTorrent peers...",
                    eta="--",
                )

            time.sleep(1)

        # Download completed!
        final_path = ""
        try:
            info = handle.get_torrent_info()
            final_path = os.path.join(DOWNLOADS_DIR, info.name())
        except Exception:
            final_path = os.path.join(DOWNLOADS_DIR, title)

        size_mb = 0.0
        if os.path.exists(final_path):
            if os.path.isfile(final_path):
                size_mb = round(os.path.getsize(final_path) / (1024 * 1024), 2)
            elif os.path.isdir(final_path):
                total_bytes = sum(
                    os.path.getsize(os.path.join(r, f))
                    for r, _, files in os.walk(final_path)
                    for f in files
                )
                size_mb = round(total_bytes / (1024 * 1024), 2)

        _update_progress(task_id, status="completed", percent=100, speed="", eta="Done")
        write_history_entry(
            title=title, source_url=url, thumbnail_url=None,
            file_path=final_path, file_format="torrent", quality="best",
            file_size_mb=size_mb, status="Completed", error_message=None,
        )

        if torrent_temp_file and os.path.exists(torrent_temp_file):
            try:
                os.remove(torrent_temp_file)
            except Exception:
                pass

    except Exception as exc:
        print(f"⚠️ [libtorrent] Engine warning/error on task {task_id}: {exc}")
        print(f"🔄 Falling back seamlessly to aria2c engine...")
        run_aria2_task(task_id, url, title, acquired_sem=acquired)
        acquired = False
    finally:
        if acquired:
            download_limiter.release()


def run_aria2_task(task_id: str, url: str, title: str, acquired_sem: bool = False):
    r"""
    Direct aria2c download — handles:
      • magnet:?xt=...        (BitTorrent magnet link)
      • https?://.+\.torrent (torrent metainfo file)
      • ftp://...             (FTP file)
      • https?://...          (any direct HTTP/S link — bypasses yt-dlp)
    Progress is streamed via the same SSE /progress-stream/<task_id> endpoint.
    """
    acquired = False
    if not acquired_sem:
        acquired = download_limiter.acquire(timeout=None)
    else:
        acquired = True

    try:
        _dequeue(task_id)
        with active_downloads_lock:
            if active_downloads.get(task_id, {}).get("status") == "cancelled":
                return

        try:
            aria2c_path = get_tool_path("aria2c")
        except Exception as e:
            _update_progress(task_id, status="failed", error=f"aria2c not found: {e}")
            write_history_entry(
                title=title, source_url=url, thumbnail_url=None,
                file_path="", file_format="auto", quality="best",
                file_size_mb=0, status="Failed", error_message=str(e),
            )
            return

        is_torrent = url.startswith("magnet:") or url.lower().endswith(".torrent")

        if is_torrent:
            cmd = [
                aria2c_path, url,
                "--dir", str(DOWNLOADS_DIR),
                "--console-log-level=notice",
                "--no-conf",
                "--summary-interval=1",
                "--allow-overwrite=true",
                "--auto-file-renaming=true",
                "--seed-time=0",
                "--enable-dht=true",
                "--enable-peer-exchange=true",
                "--bt-enable-lpd=true",
                "--bt-tracker=" + DEFAULT_BT_TRACKERS,
                "--bt-stop-timeout=600",
            ]
        else:
            cmd = [
                aria2c_path, url,
                "--dir", str(DOWNLOADS_DIR),
                "--max-connection-per-server=16",
                "--split=16",
                "--min-split-size=1M",
                "--console-log-level=notice",
                "--no-conf",
                "--summary-interval=1",
                "--allow-overwrite=true",
                "--auto-file-renaming=true",
            ]

        started_at = time.time()
        _update_progress(
            task_id, status="downloading",
            percent=0, speed="0 KiB/s", size="Connecting to peers..." if is_torrent else "--", eta="--",
            title=title, thumbnail_url=None,
        )

        import re as _re
        _aria_progress_re = _re.compile(
            r"\[#\w+\s+(?P<dl>[\d\.]+\w+)/(?P<tot>[\d\.]+\w+)(?:\((?P<pct>\d+(?:\.\d+)?)%\))?\s+.*?\bDL:(?P<spd>[^\s\]]+)(?:\s+ETA:(?P<eta>[^\s\]]+))?"
        )

        def _parse_size_bytes(s: str) -> float:
            if not s:
                return 0.0
            s_clean = s.strip().lower()
            units = {"b": 1, "k": 1024, "kib": 1024, "m": 1024**2, "mib": 1024**2, "g": 1024**3, "gib": 1024**3, "t": 1024**4, "tib": 1024**4}
            m_sz = _re.match(r"^([\d\.]+)\s*([a-z]*)$", s_clean)
            if not m_sz:
                return 0.0
            val = float(m_sz.group(1))
            unit = m_sz.group(2)
            return val * units.get(unit, 1)

        process = None
        error_lines: list[str] = []
        final_path = ""

        try:
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )

            with active_processes_lock:
                active_processes[task_id] = process

            for raw_line in process.stdout:
                with active_downloads_lock:
                    if active_downloads.get(task_id, {}).get("status") == "cancelled":
                        process.kill()
                        break

                line = raw_line.strip()
                if not line:
                    continue

                m = _aria_progress_re.search(line)
                if m:
                    groups = m.groupdict()
                    downloaded = groups.get("dl") or "0B"
                    total = groups.get("tot") or "0B"
                    pct_str = groups.get("pct")
                    speed = groups.get("spd") or "0B"
                    eta = groups.get("eta") or "--"

                    dl_bytes = _parse_size_bytes(downloaded)
                    tot_bytes = _parse_size_bytes(total)

                    if tot_bytes > 0:
                        pct = round((dl_bytes / tot_bytes) * 100.0, 1)
                    elif pct_str is not None:
                        try:
                            pct = round(float(pct_str), 1)
                        except ValueError:
                            pct = 0.0
                    else:
                        pct = 0.0

                    speed_clean = speed.split("(")[0].strip() if speed else ""
                    if speed_clean and speed_clean != "0B" and not speed_clean.lower().endswith("/s"):
                        speed_clean += "/s"
                    elif speed_clean == "0B" or not speed_clean:
                        speed_clean = "0 B/s"

                    display_size = f"{downloaded} / {total}"
                    if downloaded == "0B" and total == "0B" and is_torrent:
                        display_size = "Connecting to BitTorrent peers..."

                    _update_progress(
                        task_id,
                        percent=pct,
                        speed=speed_clean,
                        size=display_size,
                        eta=eta,
                    )
                    continue

                # Capture download path from aria2c output
                if "Download complete:" in line or "download completed" in line.lower():
                    parts = line.split(":", 1)
                    if len(parts) > 1:
                        candidate = parts[1].strip()
                        if os.path.exists(candidate):
                            final_path = candidate

                elif line.startswith("ERROR") or "errorCode" in line:
                    error_lines.append(line)

            process.wait(timeout=30)
            with active_processes_lock:
                active_processes.pop(task_id, None)

        except Exception as exc:
            error_lines.append(str(exc))
            if process:
                try:
                    process.kill()
                except Exception:
                    pass

        with active_downloads_lock:
            if active_downloads.get(task_id, {}).get("status") == "cancelled":
                _cleanup_partial_files(started_at)
                _update_progress(task_id, status="cancelled")
                return

        rc = process.returncode if process else -1

        if rc == 0:
            size_mb = 0.0
            if not final_path:
                # Try finding target in DOWNLOADS_DIR
                if title:
                    target = os.path.join(DOWNLOADS_DIR, title)
                    if os.path.exists(target):
                        final_path = target

            if final_path and os.path.exists(final_path):
                if os.path.isfile(final_path):
                    size_mb = round(os.path.getsize(final_path) / (1024 * 1024), 2)
                elif os.path.isdir(final_path):
                    total_bytes = sum(
                        os.path.getsize(os.path.join(r, f))
                        for r, _, files in os.walk(final_path)
                        for f in files
                    )
                    size_mb = round(total_bytes / (1024 * 1024), 2)

            _update_progress(task_id, status="completed", percent=100, speed="", eta="Done")
            write_history_entry(
                title=title, source_url=url, thumbnail_url=None,
                file_path=final_path, file_format="auto", quality="best",
                file_size_mb=size_mb, status="Completed", error_message=None,
            )
        else:
            err_msg = " | ".join(error_lines[-3:]) if error_lines else f"aria2c exited with code {rc}"
            _update_progress(task_id, status="failed", error=err_msg)
            write_history_entry(
                title=title, source_url=url, thumbnail_url=None,
                file_path="", file_format="auto", quality="best",
                file_size_mb=0, status="Failed", error_message=err_msg,
            )

    except Exception as e:
        _update_progress(task_id, status="failed", error=str(e))
    finally:
        if acquired:
            download_limiter.release()


@app.route("/aria2-download", methods=["POST"])
def start_aria2_download():
    """Start a direct download (torrent / FTP / HTTP). Torrent -> libtorrent (with aria2c fallback), FTP/HTTP -> aria2c."""
    data = request.get_json(force=True)
    url = (data.get("url") or "").strip()
    if not url:
        return jsonify({"error": "url is required"}), 400

    # Derive a friendly display title
    title = (data.get("title") or "").strip()
    if not title:
        if url.startswith("magnet:"):
            # Try to extract display name from dn= param
            import urllib.parse as _up
            qs = _up.parse_qs(_up.urlparse(url).query)
            dn = qs.get("dn", [""])[0]
            title = dn or "Torrent Download"
        else:
            title = url.split("?")[0].rstrip("/").split("/")[-1] or "Download"

    task_id = str(int(time.time() * 1000))

    is_torrent = url.startswith("magnet:") or url.lower().endswith(".torrent")

    with active_downloads_lock:
        _finished_downloads.pop(task_id, None)
        active_downloads[task_id] = {
            "task_id": task_id,
            "status": "queued",
            "percent": 0,
            "speed": "0 KiB/s",
            "size": "--",
            "eta": "--",
            "title": title,
            "thumbnail_url": None,
            "url": url,
            "file_format": "torrent" if is_torrent else "auto",
            "quality": "best",
        }
    _enqueue(task_id)

    if is_torrent and LIBTORRENT_AVAILABLE:
        executor.submit(run_libtorrent_task, task_id, url, title)
    else:
        executor.submit(run_aria2_task, task_id, url, title)

    with active_downloads_lock:
        position = active_downloads[task_id].get("queue_position", 1)

    return jsonify({"task_id": task_id, "status": "queued", "queue_position": position})



@app.route("/cancel/<task_id>", methods=["POST"])
def cancel_download(task_id):
    queued_task = None
    with active_downloads_lock:
        task = active_downloads.get(task_id)
        if task:
            if task.get("status") == "queued":
                queued_task = dict(task)
            task["status"] = "cancelled"

    if task:
        _update_progress(task_id, status="cancelled")

    _dequeue(task_id)

    if queued_task:
        write_history_entry(
            title=queued_task.get("title") or queued_task.get("url"),
            source_url=queued_task.get("url"),
            thumbnail_url=queued_task.get("thumbnail_url"),
            file_path="",
            file_format=queued_task.get("file_format", "mp4"),
            quality=queued_task.get("quality", "best"),
            file_size_mb=0,
            status="Cancelled",
            error_message="Cancelled by user",
        )

    with active_processes_lock:
        proc = active_processes.get(task_id)
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                proc.kill()

    return jsonify({"success": True, "message": f"Task {task_id} cancelled"})


@app.route("/progress-stream/<task_id>")
def progress_stream(task_id):
    def generate():
        with active_downloads_lock:
            current = active_downloads.get(task_id)
        if current:
            yield f"data: {json.dumps(current)}\n\n"

        while True:
            with active_downloads_lock:
                state = active_downloads.get(task_id)
            if not state:
                break
            yield f"data: {json.dumps(state)}\n\n"
            if state.get("status") in ("completed", "failed", "cancelled"):
                break
            time.sleep(0.5)

    return Response(generate(), mimetype="text/event-stream")


@app.route("/active-tasks", methods=["GET"])
def get_active_tasks():
    """Return list of all currently active or queued downloads."""
    with active_downloads_lock:
        tasks = []
        for tid, info in active_downloads.items():
            st = info.get("status")
            if st in ("queued", "downloading"):
                tasks.append({
                    "task_id": tid,
                    "title": info.get("title", "Download"),
                    "status": st,
                    "percent": info.get("percent", 0),
                    "speed": info.get("speed", "0 KiB/s"),
                    "size": info.get("size", "--"),
                    "eta": info.get("eta", "--"),
                    "queue_position": info.get("queue_position", 1),
                })
    return jsonify({"tasks": tasks})


@app.route("/history", methods=["GET"])
def get_history():
    page = int(request.args.get("page", 1))
    limit = int(request.args.get("limit", 20))
    status_filter = request.args.get("status")
    search_query = request.args.get("q", "")

    session = SessionLocal()
    try:
        query = session.query(DownloadHistory)
        if search_query:
            query = query.filter(DownloadHistory.title.ilike(f"%{search_query}%"))
        if status_filter and status_filter.lower() != "all":
            sf = status_filter.lower()
            if sf in ("completed", "failed", "cancelled"):
                query = query.filter(DownloadHistory.status.ilike(sf))
            elif sf == "torrent":
                query = query.filter(
                    or_(
                        DownloadHistory.file_format.ilike("torrent"),
                        DownloadHistory.source_url.ilike("magnet:%"),
                        DownloadHistory.source_url.ilike("%.torrent")
                    )
                )
            elif sf == "ftp":
                query = query.filter(
                    or_(
                        DownloadHistory.file_format.ilike("ftp"),
                        DownloadHistory.source_url.ilike("ftp://%"),
                        DownloadHistory.source_url.ilike("sftp://%")
                    )
                )
            elif sf == "video":
                video_exts = ["mp4", "mkv", "webm", "avi", "mov", "flv", "wmv", "m4v"]
                query = query.filter(
                    or_(*[DownloadHistory.file_format.ilike(ext) for ext in video_exts])
                )
            elif sf == "audio":
                audio_exts = ["mp3", "m4a", "wav", "flac", "aac", "ogg", "opus", "wma"]
                query = query.filter(
                    or_(*[DownloadHistory.file_format.ilike(ext) for ext in audio_exts])
                )
            elif sf == "direct":
                video_exts = ["mp4", "mkv", "webm", "avi", "mov", "flv", "wmv", "m4v"]
                audio_exts = ["mp3", "m4a", "wav", "flac", "aac", "ogg", "opus", "wma"]
                query = query.filter(
                    and_(
                        ~DownloadHistory.file_format.ilike("torrent"),
                        ~DownloadHistory.file_format.ilike("ftp"),
                        ~DownloadHistory.source_url.ilike("magnet:%"),
                        ~DownloadHistory.source_url.ilike("%.torrent"),
                        ~DownloadHistory.source_url.ilike("ftp://%"),
                        ~DownloadHistory.source_url.ilike("sftp://%"),
                        ~or_(*[DownloadHistory.file_format.ilike(ext) for ext in video_exts]),
                        ~or_(*[DownloadHistory.file_format.ilike(ext) for ext in audio_exts])
                    )
                )
            else:
                query = query.filter(DownloadHistory.status.ilike(status_filter))

        total = query.count()
        rows = (
            query.order_by(DownloadHistory.downloaded_at.desc())
            .offset((page - 1) * limit)
            .limit(limit)
            .all()
        )
        return jsonify({
            "items": [r.to_dict() for r in rows],
            "total": total,
            "page": page,
            "limit": limit,
        })
    finally:
        session.close()


@app.route("/history/<int:entry_id>", methods=["DELETE"])
def delete_history_entry(entry_id):
    session = SessionLocal()
    try:
        entry = session.get(DownloadHistory, entry_id)
        if not entry:
            return jsonify({"error": "Not found"}), 404
        session.delete(entry)
        session.commit()
        return jsonify({"success": True})
    finally:
        session.close()


@app.route("/history/clear", methods=["POST"])
def clear_history():
    session = SessionLocal()
    try:
        session.query(DownloadHistory).delete()
        session.commit()
        return jsonify({"success": True})
    finally:
        session.close()


@app.route("/open-folder", methods=["POST"])
def open_folder():
    data = request.get_json(force=True) or {}
    file_path = data.get("file_path") or ""

    system_os = platform.system()
    downloads_real = os.path.realpath(str(DOWNLOADS_DIR))

    target_to_open = None

    if file_path:
        requested_real = os.path.realpath(file_path)
        # Case-insensitive path check for Windows to avoid drive letter casing mismatches
        is_safe = (
            requested_real.lower().startswith(downloads_real.lower())
            if system_os == "Windows"
            else requested_real.startswith(downloads_real)
        )
        if not is_safe:
            return jsonify({"error": "Access denied — path outside Downloads folder"}), 403

        if os.path.exists(requested_real):
            target_to_open = requested_real

    # Fallback: if specific file is not found or empty, open Downloads directory itself
    if not target_to_open:
        target_to_open = downloads_real

    if not os.path.exists(target_to_open):
        try:
            os.makedirs(target_to_open, exist_ok=True)
        except Exception:
            return jsonify({"error": "Downloads folder not found"}), 404

    try:
        if system_os == "Windows":
            norm_target = os.path.normpath(target_to_open)
            if os.path.isfile(norm_target):
                subprocess.run(["explorer", f"/select,{norm_target}"])
            else:
                subprocess.run(["explorer", norm_target])
        elif system_os == "Darwin":
            if os.path.isfile(target_to_open):
                subprocess.run(["open", "-R", target_to_open])
            else:
                subprocess.run(["open", target_to_open])
        else:
            folder_to_open = target_to_open if os.path.isdir(target_to_open) else os.path.dirname(target_to_open)
            subprocess.run(["xdg-open", folder_to_open])
        return jsonify({"success": True, "opened": str(target_to_open)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/pick-folder", methods=["GET", "POST"])
def pick_folder():
    """Open native OS folder selection dialog and return the chosen path."""
    global DOWNLOADS_DIR
    data = (request.get_json(silent=True) or {}) if request.is_json else {}
    initial_dir = data.get("current_dir") or str(DOWNLOADS_DIR)
    if not os.path.exists(initial_dir):
        initial_dir = str(DOWNLOADS_DIR)

    system_os = platform.system()
    selected_path = None

    try:
        if system_os == "Linux":
            if shutil.which("zenity"):
                cmd = ["zenity", "--file-selection", "--directory", "--title=Select STU Download Folder"]
                if os.path.isdir(initial_dir):
                    cmd.append(f"--filename={os.path.abspath(initial_dir)}/")
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
                if res.returncode == 0 and res.stdout.strip():
                    selected_path = res.stdout.strip()
            elif shutil.which("kdialog"):
                cmd = ["kdialog", "--getexistingdirectory", initial_dir, "--title", "Select STU Download Folder"]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
                if res.returncode == 0 and res.stdout.strip():
                    selected_path = res.stdout.strip()
            else:
                try:
                    import tkinter as tk
                    from tkinter import filedialog
                    root = tk.Tk()
                    root.withdraw()
                    root.attributes("-topmost", True)
                    selected_path = filedialog.askdirectory(initialdir=initial_dir, title="Select STU Download Folder")
                    root.destroy()
                except Exception as tk_err:
                    print(f"Tkinter file dialog failed: {tk_err}")

        elif system_os == "Darwin":
            script = f'set f to (choose folder default location "{initial_dir}" with prompt "Select STU Download Folder")\\nreturn POSIX path of f'
            res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=90)
            if res.returncode == 0 and res.stdout.strip():
                selected_path = res.stdout.strip().rstrip("/")
            if not selected_path:
                try:
                    import tkinter as tk
                    from tkinter import filedialog
                    root = tk.Tk()
                    root.withdraw()
                    root.attributes("-topmost", True)
                    selected_path = filedialog.askdirectory(initialdir=initial_dir, title="Select STU Download Folder")
                    root.destroy()
                except Exception:
                    pass

        elif system_os == "Windows":
            ps_script = (
                f'Add-Type -AssemblyName System.Windows.Forms;'
                f'$dialog = New-Object System.Windows.Forms.FolderBrowserDialog;'
                f'$dialog.Description = "Select STU Download Folder";'
                f'$dialog.SelectedPath = "{initial_dir}";'
                f'if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {{ Write-Output $dialog.SelectedPath }}'
            )
            res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], capture_output=True, text=True, timeout=90)
            if res.returncode == 0 and res.stdout.strip():
                selected_path = res.stdout.strip()
            if not selected_path:
                try:
                    import tkinter as tk
                    from tkinter import filedialog
                    root = tk.Tk()
                    root.withdraw()
                    root.attributes("-topmost", True)
                    selected_path = filedialog.askdirectory(initialdir=initial_dir, title="Select STU Download Folder")
                    root.destroy()
                except Exception:
                    pass

    except subprocess.TimeoutExpired:
        return jsonify({"success": False, "error": "Folder selection timed out"}), 408
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

    if selected_path:
        norm_path = os.path.abspath(selected_path)
        try:
            p = Path(norm_path).expanduser().resolve()
            p.mkdir(parents=True, exist_ok=True)
            DOWNLOADS_DIR = p
            # Auto-persist directly to backend settings so popup closing cannot lose the change
            s = load_settings()
            s["download_dir"] = str(p)
            save_settings_to_file(s)
            print(f"[Settings] Picked download folder auto-saved to backend settings: {p}")
        except Exception as e:
            print(f"[Settings] Warning: failed to auto-save chosen directory: {e}")
        return jsonify({"success": True, "path": norm_path})
    return jsonify({"success": False, "canceled": True, "path": ""})


@app.route("/clipboard", methods=["GET"])
def get_clipboard():
    """Read system clipboard text across Linux, macOS, and Windows."""
    system_os = platform.system()
    text = ""
    try:
        if system_os == "Linux":
            # 1. Wayland wl-paste
            if shutil.which("wl-paste"):
                res = subprocess.run(["wl-paste", "--no-newline"], capture_output=True, text=True, timeout=2)
                if res.returncode == 0 and res.stdout:
                    text = res.stdout
            # 2. X11 xclip
            if not text and shutil.which("xclip"):
                res = subprocess.run(["xclip", "-selection", "clipboard", "-o"], capture_output=True, text=True, timeout=2)
                if res.returncode == 0 and res.stdout:
                    text = res.stdout
            # 3. X11 xsel
            if not text and shutil.which("xsel"):
                res = subprocess.run(["xsel", "-b", "-o"], capture_output=True, text=True, timeout=2)
                if res.returncode == 0 and res.stdout:
                    text = res.stdout
            # 4. Fallback: Tkinter
            if not text:
                try:
                    import tkinter as tk
                    root = tk.Tk()
                    root.withdraw()
                    try:
                        text = root.clipboard_get()
                    except Exception:
                        text = ""
                    root.destroy()
                except Exception:
                    pass

        elif system_os == "Darwin":
            if shutil.which("pbpaste"):
                res = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=2)
                if res.returncode == 0 and res.stdout:
                    text = res.stdout
            if not text:
                try:
                    import tkinter as tk
                    root = tk.Tk()
                    root.withdraw()
                    try:
                        text = root.clipboard_get()
                    except Exception:
                        text = ""
                    root.destroy()
                except Exception:
                    pass

        elif system_os == "Windows":
            ps_cmd = ["powershell", "-NoProfile", "-Command", "Get-Clipboard"]
            res = subprocess.run(ps_cmd, capture_output=True, text=True, timeout=2)
            if res.returncode == 0 and res.stdout:
                text = res.stdout.rstrip("\r\n")
            if not text:
                try:
                    import tkinter as tk
                    root = tk.Tk()
                    root.withdraw()
                    try:
                        text = root.clipboard_get()
                    except Exception:
                        text = ""
                    root.destroy()
                except Exception:
                    pass

        return jsonify({"success": True, "text": text.strip()})
    except Exception as e:
        return jsonify({"success": False, "error": str(e), "text": ""})




# ============================================================
# 7. ENTRYPOINT
# ============================================================

def check_and_update_ytdlp() -> dict:
    global ytdlp_update_state
    try:
        yt_dlp_path = get_tool_path("yt-dlp")
        
        # Get current version before update
        old_ver = "unknown"
        try:
            ver_proc = subprocess.run([yt_dlp_path, "--version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5)
            if ver_proc.returncode == 0:
                old_ver = ver_proc.stdout.strip()
        except Exception:
            pass

        print(f"🔍 [Tool Check] Verifying yt-dlp installation & checking for updates (current: {old_ver})...")
        res = subprocess.run(
            [yt_dlp_path, "-U"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=15
        )
        out = (res.stdout or res.stderr).strip()
        last_line = out.splitlines()[-1] if out else "Checked."
        print(f"⚡ [Tool Check] yt-dlp: {last_line}")

        is_updated = "Updated yt-dlp" in out or "Updating to version" in out
        new_ver = old_ver
        if is_updated:
            try:
                ver_proc2 = subprocess.run([yt_dlp_path, "--version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5)
                if ver_proc2.returncode == 0:
                    new_ver = ver_proc2.stdout.strip()
            except Exception:
                pass

        ytdlp_update_state.update({
            "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "version": new_ver,
            "old_version": old_ver,
            "updated": is_updated,
            "message": last_line,
            "has_notification": is_updated,
            "status": "updated" if is_updated else "up_to_date"
        })
        return ytdlp_update_state

    except subprocess.TimeoutExpired:
        print("⚠️ [Tool Check] yt-dlp update check timed out (continuing with current version)...")
        ytdlp_update_state.update({
            "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "message": "Update check timed out.",
            "status": "timeout"
        })
        return ytdlp_update_state
    except Exception as e:
        print(f"⚠️ [Tool Check] Could not check yt-dlp updates: {e}")
        ytdlp_update_state.update({
            "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "message": str(e),
            "status": "error"
        })
        return ytdlp_update_state


def verify_external_tools():
    """Verify presence of helper tools (ffmpeg, aria2c) and auto-download if missing on any platform."""
    for tool in ("ffmpeg", "aria2c"):
        try:
            path = get_tool_path(tool)
            print(f"⚡ [Tool Check] {tool} ready: {path}")
        except Exception as e:
            print(f"⚠️ [Tool Check] Could not auto-download {tool}: {e}")


def check_and_ensure_curl_cffi():
    """Auto-install curl-cffi on first run if it is not already available.

    curl-cffi enables yt-dlp to impersonate a real browser TLS fingerprint
    (Chrome/Firefox), which bypasses Cloudflare and other bot-detection
    systems.  Installation is done into the *same* Python environment that is
    currently running so no venv activation is needed.
    """
    global CURL_CFFI_AVAILABLE  # noqa: PLW0603

    if CURL_CFFI_AVAILABLE:
        print("⚡ [curl-cffi] Already installed — browser impersonation active.")
        return

    print("🔄 [curl-cffi] Not found. Installing curl-cffi for browser impersonation support...")
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "curl-cffi", "--quiet"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=120,
        )
        if result.returncode == 0:
            # Re-import after successful install
            try:
                from curl_cffi import requests as _cr  # noqa: F401
                CURL_CFFI_AVAILABLE = True
                print("✅ [curl-cffi] Installed successfully — browser impersonation active.")
            except ImportError:
                print("⚠️ [curl-cffi] Installed but import still failed. Falling back to generic user-agent.")
        else:
            err = (result.stderr or result.stdout or "unknown error").strip()
            print(f"⚠️ [curl-cffi] Auto-install failed: {err}")
            print("   ↳ Run manually:  pip install curl-cffi")
    except Exception as exc:
        print(f"⚠️ [curl-cffi] Auto-install exception: {exc}")
        print("   ↳ Run manually:  pip install curl-cffi")


def check_and_ensure_libtorrent():
    """Auto-install libtorrent on first run if it is not already available.

    libtorrent Python bindings enable native, high-performance BitTorrent downloading
    with precise progress tracking, peer management, and DHT support.
    Installation is done into the *same* Python environment running app.py.
    """
    global LIBTORRENT_AVAILABLE, lt  # noqa: PLW0603

    if LIBTORRENT_AVAILABLE:
        print("⚡ [libtorrent] Already installed — native BitTorrent engine ready.")
        return

    print("🔄 [libtorrent] Not found. Auto-installing libtorrent Python bindings...")
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "libtorrent", "--quiet"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=180,
        )
        if result.returncode == 0:
            try:
                import libtorrent as _lt
                lt = _lt
                LIBTORRENT_AVAILABLE = True
                print(f"✅ [libtorrent] Installed successfully (v{_lt.__version__}) — native BitTorrent engine active.")
            except ImportError:
                print("⚠️ [libtorrent] Installed via pip but import failed. Torrents will use aria2c engine as fallback.")
        else:
            err = (result.stderr or result.stdout or "unknown error").strip()
            print(f"⚠️ [libtorrent] Auto-install failed: {err}")
            print("   ↳ Torrents will seamlessly fall back to aria2c engine.")
    except Exception as exc:
        print(f"⚠️ [libtorrent] Auto-install exception: {exc}")
        print("   ↳ Torrents will seamlessly fall back to aria2c engine.")


if __name__ == "__main__":
    _write_pid_file()
    init_db()
    check_and_ensure_curl_cffi()
    check_and_ensure_libtorrent()
    check_and_update_ytdlp()
    verify_external_tools()

    preferred_port = load_settings().get("server_port", 5000)
    try:
        SERVER_PORT = find_available_port(preferred_port)
    except RuntimeError as exc:
        print(f"⚠️ [STU Media Downloader] {exc}")
        sys.exit(1)

    if "--prod" in sys.argv:
        from waitress import serve
        print(f"⚡ [STU Media Downloader] Running in production mode via Waitress on http://127.0.0.1:{SERVER_PORT}")
        serve(app, host="127.0.0.1", port=SERVER_PORT, threads=8)
    else:
        print(f"⚡ [STU Media Downloader] Running in development mode on http://127.0.0.1:{SERVER_PORT}")
        app.run(host="127.0.0.1", port=SERVER_PORT, debug=True, threaded=True)

