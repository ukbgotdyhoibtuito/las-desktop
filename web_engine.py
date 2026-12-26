from __future__ import annotations

import base64
import json
import mimetypes
import ctypes
import os
import platform
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


APP_ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
DATA = APP_ROOT / "data"
MODEL_DIR = DATA / "models"
TEMP_DIR = DATA / "tmp"
LOG_DIR = DATA / "logs"
HOST = "127.0.0.1"
PORT = 11435
API_BASE = f"http://{HOST}:{PORT}"
API_MODEL = "local-ai-studio"
LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# 사용자가 설정에서 바꾸는 값. ctx 는 다음 모델 실행부터, 나머지는 즉시 적용된다.
TUNING = {"ctx": 8192, "max_tokens": 2048, "temperature": 0.7}


def prepare_storage() -> None:
    folders = (DATA, MODEL_DIR, DATA / "attachments", DATA / "outputs",
               DATA / "cache", TEMP_DIR, LOG_DIR, DATA / "runtime_home", DATA / "workspace")
    try:
        for folder in folders:
            folder.mkdir(parents=True, exist_ok=True)
        probe = DATA / ".write-check"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise RuntimeError(
            "앱 폴더에 데이터를 저장할 수 없습니다. 쓰기 가능한 폴더로 앱 전체를 옮겨 주세요.\n"
            f"{exc}"
        ) from exc


def runtime_environment() -> dict[str, str]:
    env = os.environ.copy()
    home = DATA / "runtime_home"
    local = home / "AppData" / "Local"
    roaming = home / "AppData" / "Roaming"
    for folder in (home, local, roaming, TEMP_DIR, DATA / "cache"):
        folder.mkdir(parents=True, exist_ok=True)
    env.update({
        "HOME": str(home),
        "USERPROFILE": str(home),
        "APPDATA": str(roaming),
        "LOCALAPPDATA": str(local),
        "TEMP": str(TEMP_DIR),
        "TMP": str(TEMP_DIR),
        "TMPDIR": str(TEMP_DIR),
        "XDG_CACHE_HOME": str(DATA / "cache"),
        "HF_HOME": str(DATA / "cache" / "huggingface"),
        "HF_HUB_CACHE": str(DATA / "cache" / "huggingface" / "hub"),
        "LLAMA_CACHE": str(DATA / "cache" / "llama.cpp"),
    })
    return env


def list_local_models() -> list[Path]:
    prepare_storage()
    return sorted(
        (p for p in MODEL_DIR.iterdir()
         if p.is_file() and p.suffix.lower() == ".gguf" and "mmproj" not in p.name.lower()),
        key=lambda p: p.name.casefold(),
    )


def list_local_projectors() -> list[Path]:
    prepare_storage()
    return sorted(
        (p for p in MODEL_DIR.iterdir()
         if p.is_file() and p.suffix.lower() == ".gguf" and "mmproj" in p.name.lower()),
        key=lambda p: p.name.casefold(),
    )


def image_data_url(path: str | Path) -> str:
    image_path = Path(path).resolve()
    if image_path.parent != (DATA / "attachments").resolve() or not image_path.is_file():
        raise RuntimeError("앱 내부에 저장된 이미지 첨부만 사용할 수 있습니다.")
    mime = mimetypes.guess_type(image_path.name)[0] or "image/png"
    if mime not in ("image/png", "image/jpeg", "image/webp"):
        raise RuntimeError("지원하지 않는 이미지 형식입니다.")
    return "data:" + mime + ";base64," + base64.b64encode(image_path.read_bytes()).decode("ascii")


def build_api_messages(messages: list[dict]) -> list[dict]:
    result = []
    for message in messages:
        text = str(message.get("content") or "")
        images = message.get("images") or []
        if images:
            parts = [{"type": "text", "text": text}]
            for image_path in images:
                path = Path(image_path).resolve()
                if path.parent != (DATA / "attachments").resolve() or not path.is_file():
                    continue
                mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
                if mime in ("image/png", "image/jpeg", "image/webp"):
                    parts.append({"type": "image_url", "image_url": {"url": image_data_url(path)}})
                elif path.suffix.lower() in {".txt", ".md", ".csv", ".json", ".py", ".js", ".ts", ".html", ".css", ".xml", ".yaml", ".yml", ".log"} and path.stat().st_size <= 1024 * 1024:
                    try:
                        parts[0]["text"] += f"\n\n[첨부 파일: {path.name}]\n{path.read_text(encoding='utf-8')}"
                    except UnicodeDecodeError:
                        parts[0]["text"] += f"\n\n[첨부 파일 {path.name}: UTF-8 텍스트로 읽을 수 없음]"
                else:
                    parts[0]["text"] += f"\n\n[첨부 파일: {path.name}. 본문 추출 미지원 형식]"
            result.append({"role": message["role"], "content": parts})
        else:
            result.append({"role": message["role"], "content": text})
    return result


def _estimate_tokens(message: dict) -> int:
    content = message.get("content")
    if isinstance(content, list):
        total = 8
        for part in content:
            if part.get("type") == "text":
                total += int(len(part.get("text", "")) / 1.5)
            else:
                total += 700
        return total
    return int(len(str(content or "")) / 1.5) + 8


def trim_messages(api_messages: list[dict], reserve: int = 0) -> list[dict]:
    """컨텍스트를 넘기지 않도록 오래된 메시지부터 덜어낸다. 가장 최근 메시지는 항상 남긴다."""
    budget = TUNING["ctx"] - TUNING["max_tokens"] - 400 - reserve
    kept: list[dict] = []
    used = 0
    for message in reversed(api_messages):
        cost = _estimate_tokens(message)
        if kept and used + cost > budget:
            break
        kept.append(message)
        used += cost
    kept.reverse()
    return kept


def detect_hardware() -> dict:
    """RAM, CPU 스레드, GPU 이름·VRAM을 가볍게 확인한다. 알 수 없는 값은 None."""
    info = {"threads": os.cpu_count() or 1, "ram_total_gb": None, "ram_free_gb": None, "gpus": []}
    try:
        if sys.platform == "win32":
            class MemoryStatus(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
                            ("total", ctypes.c_ulonglong), ("avail", ctypes.c_ulonglong),
                            ("page_total", ctypes.c_ulonglong), ("page_avail", ctypes.c_ulonglong),
                            ("virt_total", ctypes.c_ulonglong), ("virt_avail", ctypes.c_ulonglong),
                            ("ext", ctypes.c_ulonglong)]
            status = MemoryStatus()
            status.length = ctypes.sizeof(MemoryStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            info["ram_total_gb"] = status.total / 1024 ** 3
            info["ram_free_gb"] = status.avail / 1024 ** 3
        else:
            values = {}
            for line in Path("/proc/meminfo").read_text().splitlines():
                key, _, rest = line.partition(":")
                values[key] = int(rest.split()[0]) / 1024 ** 2
            info["ram_total_gb"] = values.get("MemTotal")
            info["ram_free_gb"] = values.get("MemAvailable")
    except Exception:
        pass
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=6, creationflags=flags,
        ).stdout
        for line in out.strip().splitlines():
            name, _, memory = line.rpartition(",")
            info["gpus"].append({"name": name.strip(), "vram_gb": int(memory.strip()) / 1024})
    except Exception:
        pass
    if not info["gpus"] and sys.platform == "win32":
        try:
            out = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name"],
                capture_output=True, text=True, timeout=10, creationflags=flags,
            ).stdout
            for line in out.splitlines():
                if line.strip():
                    info["gpus"].append({"name": line.strip(), "vram_gb": None})
        except Exception:
            pass
    return info


def model_budget_gb(hardware: dict) -> float | None:
    """쾌적하게 돌릴 수 있는 모델 파일 크기(GB)의 대략적인 상한."""
    ram = hardware.get("ram_total_gb")
    vram = max((gpu["vram_gb"] for gpu in hardware.get("gpus", []) if gpu.get("vram_gb")), default=None)
    if vram:
        return max(0.5, vram - 1.5)
    if ram:
        return max(0.5, ram * 0.45 - 1.0)
    return None




def valid_repo_id(repo: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo.strip()))




class LocalEngine:
    def __init__(self):
        self.process: subprocess.Popen | None = None
        self.model_path: Path | None = None
        self.projector_path: Path | None = None
        self.backend = ""
        self.lock = threading.RLock()

    def _find_server(self, backend: str) -> Path | None:
        folder = APP_ROOT / "runtime" / "llama" / backend
        if not folder.is_dir():
            return None
        matches = list(folder.rglob("llama-server.exe"))
        return matches[0] if matches else None

    def _port_is_open(self) -> bool:
        try:
            with socket.create_connection((HOST, PORT), timeout=0.25):
                return True
        except OSError:
            return False

    def _vulkan_available(self, executable: Path) -> bool:
        try:
            result = subprocess.run(
                [str(executable), "--list-devices"],
                cwd=str(executable.parent), env=runtime_environment(),
                capture_output=True, text=True, timeout=25,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            output = (result.stdout or "") + "\n" + (result.stderr or "")
            return result.returncode == 0 and bool(re.search(r"\bVulkan\d*\s*:", output, re.I))
        except Exception:
            return False

    def _tail_log(self, path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8", errors="replace")[-2500:]
        except OSError:
            return "로그 파일을 읽을 수 없습니다."

    def _launch_backend(
        self, backend: str, executable: Path, model_path: Path, projector_path: Path | None
    ) -> tuple[bool, str]:
        log_path = LOG_DIR / f"llama-server-{backend}.log"
        command = [
            str(executable), "--model", str(model_path),
            "--host", HOST, "--port", str(PORT),
            "--alias", API_MODEL, "--ctx-size", str(TUNING["ctx"]), "--parallel", "1",
            "--n-gpu-layers", "auto", "--fit", "on", "--flash-attn", "auto", "--jinja",
        ]
        if projector_path is not None:
            command.extend(["--mmproj", str(projector_path)])
        log_handle = log_path.open("ab")
        try:
            self.process = subprocess.Popen(
                command, cwd=str(APP_ROOT), env=runtime_environment(),
                stdin=subprocess.DEVNULL, stdout=log_handle, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        finally:
            log_handle.close()
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline:
            if self.process is None or self.process.poll() is not None:
                detail = self._tail_log(log_path)
                self.stop()
                return False, f"{backend.upper()} 엔진 실행 실패.\n{detail}"
            try:
                with LOCAL_OPENER.open(API_BASE + "/health", timeout=1.5) as response:
                    if response.status == 200:
                        self.model_path = model_path
                        self.backend = backend
                        return True, f"{backend.upper()} 가속으로 모델을 불러왔습니다."
            except Exception:
                pass
            time.sleep(0.5)
        detail = self._tail_log(log_path)
        self.stop()
        return False, f"{backend.upper()} 엔진 준비 시간이 초과됐습니다.\n{detail}"

    def start(self, model_path: Path, projector_path: Path | None = None) -> str:
        model_path = model_path.resolve()
        if model_path.parent != MODEL_DIR.resolve() or not model_path.is_file() or model_path.suffix.lower() != ".gguf":
            raise RuntimeError("앱 내부에 저장된 GGUF 모델을 선택해야 합니다.")
        if projector_path is not None:
            projector_path = projector_path.resolve()
            if (
                projector_path.parent != MODEL_DIR.resolve()
                or not projector_path.is_file()
                or projector_path.suffix.lower() != ".gguf"
                or "mmproj" not in projector_path.name.lower()
            ):
                raise RuntimeError("비전 projector는 앱 내부의 mmproj GGUF 파일이어야 합니다.")
        with self.lock:
            if self.process and self.process.poll() is None:
                if self.model_path == model_path and getattr(self, "projector_path", None) == projector_path:
                    return f"{self.backend.upper()} 엔진이 이미 실행 중입니다."
                self.stop()
            if self._port_is_open():
                raise RuntimeError(
                    f"127.0.0.1:{PORT} 포트가 이미 사용 중입니다. 다른 프로그램에 연결하지 않고 실행을 중단했습니다."
                )
            vulkan_exe = self._find_server("vulkan")
            cpu_exe = self._find_server("cpu")
            if not cpu_exe:
                raise RuntimeError("앱에 포함된 CPU 엔진 파일이 없습니다. 완성된 Windows 배포 폴더를 사용하세요.")
            attempts: list[tuple[str, Path]] = []
            if vulkan_exe and self._vulkan_available(vulkan_exe):
                attempts.append(("vulkan", vulkan_exe))
            attempts.append(("cpu", cpu_exe))
            failures = []
            for backend, executable in attempts:
                ok, message = self._launch_backend(backend, executable, model_path, projector_path)
                if ok:
                    self.projector_path = projector_path
                    return message
                failures.append(message)
            raise RuntimeError("\n\n".join(failures))

    def is_running(self) -> bool:
        return bool(self.process and self.process.poll() is None and self.model_path)

    def stop(self) -> None:
        with self.lock:
            process, self.process = self.process, None
            self.model_path = None
            self.projector_path = None
            self.backend = ""
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)


