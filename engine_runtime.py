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

from PySide6.QtCore import QThread, Signal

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
                parts.append({"type": "image_url", "image_url": {"url": image_data_url(image_path)}})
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


class HardwareWorker(QThread):
    detected = Signal(dict)

    def run(self) -> None:
        self.detected.emit(detect_hardware())


class BenchWorker(QThread):
    finished_ok = Signal(dict)
    failed = Signal(str)

    def run(self) -> None:
        payload = {
            "model": API_MODEL, "temperature": 0, "max_tokens": 96, "stream": False,
            "messages": [{"role": "user", "content": "로컬 AI의 장점을 세 문장으로 설명해 줘."}],
        }
        request = urllib.request.Request(
            API_BASE + "/v1/chat/completions", data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        started = time.perf_counter()
        try:
            with LOCAL_OPENER.open(request, timeout=300) as response:
                result = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            self.failed.emit(str(exc))
            return
        elapsed = time.perf_counter() - started
        timings = result.get("timings") or {}
        tokens = (result.get("usage") or {}).get("completion_tokens") or 0
        speed = timings.get("predicted_per_second") or (tokens / elapsed if tokens and elapsed else None)
        self.finished_ok.emit({
            "generation_tps": round(speed, 1) if speed else None,
            "prompt_tps": round(timings["prompt_per_second"], 1) if timings.get("prompt_per_second") else None,
            "elapsed_s": round(elapsed, 2), "tokens": tokens,
        })


def valid_repo_id(repo: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo.strip()))


class HuggingFaceCatalogWorker(QThread):
    completed = Signal(bool, str, object)

    def __init__(self, repo_id: str):
        super().__init__()
        self.repo_id = repo_id.strip()

    def run(self) -> None:
        if not valid_repo_id(self.repo_id):
            self.completed.emit(False, "Hugging Face 저장소 주소는 사용자/모델 형식으로 입력하세요.", [])
            return
        url = "https://huggingface.co/api/models/" + urllib.parse.quote(self.repo_id, safe="/") + "?blobs=true"
        request = urllib.request.Request(url, headers={"User-Agent": "Local-AI-Studio-Desktop"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8"))
            files = []
            for item in payload.get("siblings", []):
                name = item.get("rfilename", "")
                lower = name.lower()
                if not lower.endswith(".gguf"):
                    continue
                if re.search(r"-\d{5}-of-\d{5}\.gguf$", lower):
                    continue
                size = item.get("size")
                if size is None:
                    size = (item.get("lfs") or {}).get("size")
                files.append({"name": name, "size": size})
            files.sort(key=lambda row: row["name"].casefold())
            if not files:
                self.completed.emit(
                    False,
                    "GGUF 모델 또는 mmproj 비전 인코더 파일을 찾지 못했습니다. 분할 GGUF는 아직 지원하지 않습니다.",
                    [],
                )
                return
            self.completed.emit(True, f"GGUF 파일 {len(files)}개를 찾았습니다.", files)
        except urllib.error.HTTPError as exc:
            self.completed.emit(
                False,
                f"Hugging Face 요청 실패 ({exc.code}). 비공개 또는 접근 승인 필요 모델인지 확인하세요.",
                [],
            )
        except Exception as exc:
            self.completed.emit(False, f"모델 목록을 불러오지 못했습니다: {exc}", [])


class HuggingFaceSearchWorker(QThread):
    """Hugging Face 에서 GGUF 모델을 이름으로 검색한다(다운로드 많은 순)."""
    completed = Signal(bool, str, object)

    def __init__(self, query: str):
        super().__init__()
        self.query = query.strip()

    def run(self) -> None:
        params = urllib.parse.urlencode({
            "search": self.query, "filter": "gguf", "sort": "downloads", "direction": "-1", "limit": "24",
        })
        request = urllib.request.Request(
            "https://huggingface.co/api/models?" + params, headers={"User-Agent": "Local-AI-Studio-Desktop"})
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                payload = json.loads(response.read().decode("utf-8"))
            results = [
                {"id": item.get("id", ""), "downloads": item.get("downloads", 0), "likes": item.get("likes", 0)}
                for item in payload if item.get("id")
            ]
            if not results:
                self.completed.emit(False, "검색 결과가 없습니다. 다른 이름으로 검색해 보세요.", [])
                return
            self.completed.emit(True, f"GGUF 모델 {len(results)}개를 찾았습니다.", results)
        except Exception as exc:
            self.completed.emit(False, f"검색하지 못했습니다: {exc}", [])


def parse_repo_input(text: str) -> str:
    """'owner/name' 이나 huggingface.co 주소에서 저장소 ID를 뽑는다. 아니면 빈 문자열."""
    text = text.strip()
    match = re.search(r"huggingface\.co/([\w.-]+/[\w.-]+)", text)
    candidate = match.group(1) if match else text
    return candidate if valid_repo_id(candidate) else ""


class ModelDownloadWorker(QThread):
    progress = Signal(int, str)
    completed = Signal(bool, str, str)

    def __init__(self, repo_id: str, filename: str, dest_dir: Path | None = None,
                 extensions: tuple[str, ...] = (".gguf",)):
        super().__init__()
        self.repo_id = repo_id.strip()
        self.filename = filename
        self.dest_dir = dest_dir or MODEL_DIR
        self.extensions = extensions
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        if not valid_repo_id(self.repo_id) or not self.filename.lower().endswith(self.extensions):
            self.completed.emit(False, "저장소 또는 모델 파일 이름이 올바르지 않습니다.", "")
            return
        repo_slug = re.sub(r"[^A-Za-z0-9_.-]+", "__", self.repo_id)
        file_slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(self.filename).name)
        target = self.dest_dir / f"{repo_slug}__{file_slug}"
        partial = TEMP_DIR / (target.name + ".part")
        if target.exists() and target.stat().st_size > 0:
            self.completed.emit(True, f"이미 다운로드된 모델입니다: {target.name}", str(target))
            return
        url = (
            "https://huggingface.co/" + urllib.parse.quote(self.repo_id, safe="/")
            + "/resolve/main/" + urllib.parse.quote(self.filename, safe="/")
            + "?download=true"
        )
        request = urllib.request.Request(url, headers={"User-Agent": "Local-AI-Studio-Desktop"})
        try:
            self.dest_dir.mkdir(parents=True, exist_ok=True)
            TEMP_DIR.mkdir(parents=True, exist_ok=True)
            with urllib.request.urlopen(request, timeout=60) as response, partial.open("wb") as output:
                total = int(response.headers.get("Content-Length") or 0)
                done = 0
                while True:
                    if self.cancel_event.is_set():
                        raise InterruptedError("다운로드를 취소했습니다.")
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
                    done += len(chunk)
                    percent = int(done * 100 / total) if total else -1
                    self.progress.emit(percent, f"다운로드 중 · {done / (1024 ** 3):.2f} GB")
            if self.cancel_event.is_set():
                raise InterruptedError("다운로드를 취소했습니다.")
            if total and done < total:
                raise RuntimeError("연결이 끊겨 파일을 끝까지 받지 못했습니다. 다시 시도해 주세요.")
            if not partial.exists() or partial.stat().st_size == 0:
                raise RuntimeError("다운로드 파일이 비어 있습니다.")
            os.replace(partial, target)
            self.completed.emit(True, f"다운로드 완료: {target.name}", str(target))
        except InterruptedError as exc:
            partial.unlink(missing_ok=True)
            self.completed.emit(False, str(exc), "")
        except Exception as exc:
            partial.unlink(missing_ok=True)
            self.completed.emit(False, f"모델 다운로드 실패: {exc}", "")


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


class EngineStartWorker(QThread):
    completed = Signal(bool, str)

    def __init__(
        self, engine: LocalEngine, model_path: Path, projector_path: Path | None = None
    ):
        super().__init__()
        self.engine = engine
        self.model_path = model_path
        self.projector_path = projector_path

    def run(self) -> None:
        try:
            self.completed.emit(True, self.engine.start(self.model_path, self.projector_path))
        except Exception as exc:
            self.completed.emit(False, str(exc))


class ChatWorker(QThread):
    token = Signal(str)
    completed = Signal(dict)
    failed = Signal(str)

    def __init__(self, messages: list[dict]):
        super().__init__()
        self.messages = messages
        self.cancel_event = threading.Event()
        self._sock = None

    def stop(self) -> None:
        self.cancel_event.set()
        sock = self._sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)  # 대기 중인 readline 을 즉시 깨운다
            except OSError:
                pass

    def run(self) -> None:
        payload = {
            "model": API_MODEL,
            "messages": trim_messages(build_api_messages(self.messages)),
            "stream": True,
            "temperature": TUNING["temperature"],
            "max_tokens": TUNING["max_tokens"],
        }
        request = urllib.request.Request(
            API_BASE + "/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        started = time.perf_counter()
        first_token = None
        usage = {}
        response = None
        try:
            response = LOCAL_OPENER.open(request, timeout=3600)
            self._sock = getattr(getattr(getattr(response, "fp", None), "raw", None), "_sock", None)
            while not self.cancel_event.is_set():
                line = response.readline()
                if not line:
                    break
                line = line.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    event = json.loads(data)
                except json.JSONDecodeError:
                    continue
                event_usage = event.get("usage")
                if isinstance(event_usage, dict):
                    usage = event_usage
                choices = event.get("choices") or []
                if choices:
                    delta = choices[0].get("delta") or {}
                    content = delta.get("content", "")
                    if isinstance(content, str) and content:
                        if first_token is None:
                            first_token = time.perf_counter()
                        self.token.emit(content)
            elapsed = max(time.perf_counter() - started, 0.001)
            completion_tokens = int(usage.get("completion_tokens") or 0)
            elapsed_after_first = max(elapsed - (first_token - started if first_token else 0), 0.001)
            self.completed.emit({
                "cancelled": self.cancel_event.is_set(),
                "ttft_s": round(first_token - started, 3) if first_token else None,
                "tokens_per_second": round(completion_tokens / elapsed_after_first, 2) if completion_tokens and first_token else None,
            })
        except urllib.error.HTTPError as exc:
            if self.cancel_event.is_set():
                self.completed.emit({"cancelled": True})
            else:
                try:
                    detail = exc.read().decode("utf-8", "replace").strip()
                except Exception:
                    detail = ""
                message = f"HTTP {exc.code} {exc.reason}"
                if detail:
                    try:
                        parsed = json.loads(detail)
                        detail = parsed.get("error", {}).get("message") or parsed.get("message") or detail
                    except (json.JSONDecodeError, AttributeError):
                        pass
                    message += f": {detail[:1200]}"
                self.failed.emit(message)
        except Exception as exc:
            if self.cancel_event.is_set():
                self.completed.emit({"cancelled": True})
            else:
                self.failed.emit(str(exc))
        finally:
            self._sock = None
            if response is not None:
                response.close()
