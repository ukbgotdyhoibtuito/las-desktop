"""이미지 생성: stable-diffusion.cpp(sd-cli) 를 앱이 직접 실행한다. 모델·결과는 모두 앱 폴더(data/) 안에 저장된다."""
from __future__ import annotations

import re
import secrets
import subprocess
import threading
import time
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from engine_runtime import DATA, LOG_DIR, TEMP_DIR, APP_ROOT, runtime_environment

IMAGE_MODEL_DIR = DATA / "image_models"
OUTPUT_DIR = DATA / "outputs"
IMAGE_MODEL_SUFFIXES = (".gguf", ".safetensors", ".ckpt")
GENERATION_TIMEOUT = 900

# 추천 이미지 모델. 저장소의 GGUF 파일 목록은 받을 때 실시간으로 조회한다.
IMAGE_CATALOG = [
    # 종합 이미지 품질 기준 오름차순: 가벼운 모델부터 고품질 모델 순서로 표시한다.
    {"key": "sd-turbo", "name": "Stable Diffusion Turbo", "repo": "samoudi/sd-turbo-gguf",
     "gb": 1.9, "lang": "영어 프롬프트", "desc": "생성 속도를 최우선으로 하는 경량 모델. 이미지 품질보다 빠른 결과가 필요할 때 적합합니다."},
    {"key": "sd15", "name": "Stable Diffusion 1.5", "repo": "gpustack/stable-diffusion-v1-5-GGUF",
     "gb": 2.0, "lang": "영어 프롬프트", "desc": "가볍고 호환성이 좋은 기본 모델. 512px 이미지 생성에 적합합니다."},
    {"key": "sdxl-turbo", "name": "SDXL Turbo", "repo": "FraserB-dev/sdxl-turbo-gguf",
     "gb": 2.7, "lang": "영어 프롬프트", "desc": "SDXL 기반 고속 생성 모델. 일반 SDXL보다 품질보다 속도를 우선합니다."},
    {"key": "sdxl-lightning", "name": "SDXL Lightning", "repo": "OlegSkutte/SDXL-Lightning-GGUF",
     "gb": 4.1, "lang": "영어 프롬프트", "desc": "품질과 생성 속도의 균형이 좋은 SDXL 파생 모델. 4스텝 생성에 특화되어 있습니다."},
    {"key": "sdxl", "name": "Stable Diffusion XL 1.0", "repo": "gpustack/stable-diffusion-xl-base-1.0-GGUF",
     "gb": 5.5, "lang": "영어 프롬프트", "desc": "목록 중 이미지 품질을 우선하는 기본 모델. 선명한 1024px 이미지에 적합하며 메모리가 더 필요합니다."}
]


def list_image_models() -> list[Path]:
    IMAGE_MODEL_DIR.mkdir(parents=True, exist_ok=True)
    return sorted(
        (p for p in IMAGE_MODEL_DIR.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_MODEL_SUFFIXES),
        key=lambda p: p.name.casefold(),
    )


def pick_image_file(files: list[dict]) -> dict | None:
    """이미지 모델 파일 중 품질/용량 균형이 좋은 양자화를 고른다."""
    for token in ("q8_0", "q5_0", "q4_0", "q4_k", "f16"):
        for item in files:
            if token in item["name"].lower():
                return item
    return files[0] if files else None


def default_params(model_path: str | Path) -> dict:
    name = Path(model_path).name.lower()
    if "turbo" in name or "lightning" in name or "schnell" in name:
        return {"steps": 4, "cfg": 1.0}
    if "xl" in name:
        return {"steps": 25, "cfg": 6.0}
    return {"steps": 20, "cfg": 7.0}


def find_sd_cli(backend: str) -> Path | None:
    folder = APP_ROOT / "runtime" / "sd" / backend
    if not folder.is_dir():
        return None
    for name in ("sd-cli.exe", "sd.exe"):
        matches = list(folder.rglob(name))
        if matches:
            return matches[0]
    return None


def engine_available() -> bool:
    return bool(find_sd_cli("vulkan") or find_sd_cli("cpu"))


def _clamp(value, low, high, default):
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


def generate_image(prompt: str, model_path: str | Path, negative: str = "", width: int = 512, height: int = 512,
                   steps: int | None = None, cfg: float | None = None, seed: int = -1,
                   on_progress=None, cancel: threading.Event | None = None) -> Path:
    """이미지를 만들어 저장하고 경로를 돌려준다. 실패하면 RuntimeError."""
    prompt = (prompt or "").strip()
    if not prompt:
        raise RuntimeError("프롬프트가 비어 있습니다.")
    model_path = Path(model_path)
    if not model_path.is_file():
        raise RuntimeError("이미지 모델을 찾을 수 없습니다. 이미지 생성 화면에서 모델을 받아 주세요.")
    backends = [(b, find_sd_cli(b)) for b in ("vulkan", "cpu")]
    backends = [(b, exe) for b, exe in backends if exe]
    if not backends:
        raise RuntimeError("이미지 생성 엔진(stable-diffusion.cpp)이 이 빌드에 포함되어 있지 않습니다.")
    defaults = default_params(model_path)
    width = _clamp(width, 256, 1024, 512) // 64 * 64
    height = _clamp(height, 256, 1024, 512) // 64 * 64
    steps = _clamp(steps if steps is not None else defaults["steps"], 1, 60, defaults["steps"])
    try:
        cfg = max(0.0, min(20.0, float(cfg if cfg is not None else defaults["cfg"])))
    except (TypeError, ValueError):
        cfg = defaults["cfg"]
    seed = int(seed) if str(seed).lstrip("-").isdigit() else -1
    if seed < 0:
        seed = secrets.randbelow(2 ** 31)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output = OUTPUT_DIR / f"image-{time.strftime('%Y%m%d-%H%M%S')}-{seed}.png"
    errors = []
    for backend, executable in backends:
        command = [
            str(executable), "-m", str(model_path), "-p", prompt, "-o", str(output),
            "-W", str(width), "-H", str(height), "--steps", str(steps), "--cfg-scale", str(cfg),
            "--seed", str(seed),
        ]
        if negative.strip():
            command += ["-n", negative.strip()]
        log_path = LOG_DIR / f"sd-{backend}.log"
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        started = time.time()
        tail: list[str] = []
        try:
            process = subprocess.Popen(
                command, cwd=str(executable.parent), env=runtime_environment(),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            errors.append(f"{backend}: {exc}")
            continue
        killer = threading.Timer(GENERATION_TIMEOUT, process.kill)
        killer.start()
        if cancel is not None:  # 출력이 없는 구간에도 취소가 바로 먹도록 따로 지켜본다
            def watch(running=process):
                while running.poll() is None:
                    if cancel.wait(0.2):
                        running.kill()
                        return
            threading.Thread(target=watch, daemon=True).start()
        try:
            assert process.stdout is not None
            for line in process.stdout:
                line = line.rstrip()
                if not line:
                    continue
                tail.append(line)
                del tail[:-40]
                match = re.search(r"(\d+)/(\d+)\s*-", line)
                if match and on_progress and int(match.group(2)) == steps:  # 모델 불러오기 막대는 뺀다
                    on_progress(int(match.group(1)), int(match.group(2)))
            process.wait()
        finally:
            killer.cancel()
        if cancel is not None and cancel.is_set():
            raise RuntimeError("이미지 생성을 취소했습니다.")
        try:
            log_path.write_text("\n".join(tail), encoding="utf-8")
        except OSError:
            pass
        if process.returncode == 0 and output.is_file() and output.stat().st_size > 0:
            return output
        errors.append(f"{backend}({time.time() - started:.0f}초): " + (tail[-1] if tail else f"종료 코드 {process.returncode}"))
    raise RuntimeError("이미지 생성에 실패했습니다. " + " / ".join(errors))


class ImageGenWorker(QThread):
    progress = Signal(int, int)
    completed = Signal(bool, str)

    def __init__(self, **params):
        super().__init__()
        self.params = params
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            path = generate_image(on_progress=lambda a, b: self.progress.emit(a, b),
                                  cancel=self.cancel_event, **self.params)
            self.completed.emit(True, str(path))
        except Exception as exc:
            self.completed.emit(False, str(exc))
