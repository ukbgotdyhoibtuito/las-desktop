from __future__ import annotations
import os, sys, time, secrets, subprocess, threading, platform
from pathlib import Path
from PySide6.QtCore import Qt, QThread, Signal, QSize
from PySide6.QtGui import QPixmap, QAction
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton, QLineEdit,
    QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox, QSlider, QListWidget,
    QListWidgetItem, QFileDialog, QMessageBox, QVBoxLayout, QHBoxLayout,
    QGridLayout, QSplitter, QScrollArea, QProgressBar, QDialog, QFormLayout
)

FROZEN = getattr(sys, "frozen", False)
ROOT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent
DATA = ROOT / "data"
MODELS = DATA / "models"
OUTPUTS = DATA / "library"
RUNTIME = ROOT / "runtime" / "sd"

# Keep application data, temporary files and common AI/GPU caches beside the app.
# These environment variables are set before Qt and the image engine are loaded.
PORTABLE = DATA / "portable"
PORTABLE_TEMP = PORTABLE / "temp"
PORTABLE_PROFILE = PORTABLE / "profile"
PORTABLE_CACHE = PORTABLE / "cache"
PORTABLE_PATHS = {
    "TEMP": PORTABLE_TEMP,
    "TMP": PORTABLE_TEMP,
    "TMPDIR": PORTABLE_TEMP,
    "HOME": PORTABLE_PROFILE,
    "USERPROFILE": PORTABLE_PROFILE,
    "APPDATA": PORTABLE_PROFILE / "Roaming",
    "LOCALAPPDATA": PORTABLE_PROFILE / "Local",
    "XDG_CACHE_HOME": PORTABLE_CACHE / "xdg",
    "XDG_CONFIG_HOME": PORTABLE_PROFILE / "config",
    "HF_HOME": PORTABLE_CACHE / "huggingface",
    "HUGGINGFACE_HUB_CACHE": PORTABLE_CACHE / "huggingface" / "hub",
    "TRANSFORMERS_CACHE": PORTABLE_CACHE / "huggingface" / "transformers",
    "TORCH_HOME": PORTABLE_CACHE / "torch",
    "CUDA_CACHE_PATH": PORTABLE_CACHE / "cuda",
    "TRITON_CACHE_DIR": PORTABLE_CACHE / "triton",
    "NUMBA_CACHE_DIR": PORTABLE_CACHE / "numba",
    "PIP_CACHE_DIR": PORTABLE_CACHE / "pip",
    "MESA_SHADER_CACHE_DIR": PORTABLE_CACHE / "mesa",
}
for key, path in PORTABLE_PATHS.items():
    path.mkdir(parents=True, exist_ok=True)
    os.environ[key] = str(path)

for folder in (MODELS, OUTPUTS, RUNTIME):
    folder.mkdir(parents=True, exist_ok=True)

BG = "#111318"
SIDE = "#191c22"
PANEL = "#191c22"
PANEL2 = "#21252d"
BORDER = "#2b303a"
TEXT = "#e6e9ef"
MUTED = "#9099a8"
ACCENT = "#6b8cff"

def engine_path():
    for backend in ("vulkan", "cpu"):
        folder = RUNTIME / backend
        if folder.exists():
            for exe in folder.rglob("sd-cli.exe"):
                return exe
            for exe in folder.rglob("sd.exe"):
                return exe
    return None


def detect_hardware():
    """Best-effort local hardware inventory; no remote service is used."""
    info = {"cpu": platform.processor() or platform.machine(), "ram_gb": 0.0,
            "gpu": "GPU 정보를 확인할 수 없음", "vram_gb": 0.0, "nvidia": False}
    try:
        import psutil
        info["ram_gb"] = round(psutil.virtual_memory().total / (1024 ** 3), 1)
    except Exception:
        try:
            import ctypes
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            mem = MEMORYSTATUSEX()
            mem.dwLength = ctypes.sizeof(mem)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
                info["ram_gb"] = round(mem.ullTotalPhys / (1024 ** 3), 1)
        except Exception:
            pass
    try:
        probe = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if probe.returncode == 0 and probe.stdout.strip():
            parts = [p.strip() for p in probe.stdout.strip().splitlines()[0].split(",", 1)]
            info["gpu"] = parts[0]
            info["vram_gb"] = round(float(parts[1]) / 1024, 1) if len(parts) > 1 else 0.0
            info["nvidia"] = True
    except Exception:
        pass
    if not info["nvidia"] and platform.system() == "Windows":
        try:
            command = "Get-CimInstance Win32_VideoController | Select-Object -First 1 Name,AdapterRAM | ConvertTo-Json -Compress"
            probe = subprocess.run(["powershell", "-NoProfile", "-Command", command],
                capture_output=True, text=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if probe.returncode == 0 and probe.stdout.strip():
                import json
                gpu = json.loads(probe.stdout.strip())
                info["gpu"] = str(gpu.get("Name") or info["gpu"])
                adapter_ram = int(gpu.get("AdapterRAM") or 0)
                if adapter_ram > 0:
                    info["vram_gb"] = round(adapter_ram / (1024 ** 3), 1)
        except Exception:
            pass
    return info


def recommended_sdxl_settings(hardware):
    """Conservative presets to reduce memory pressure on smaller PCs."""
    vram = hardware.get("vram_gb", 0)
    ram = hardware.get("ram_gb", 0)
    if vram >= 12:
        return {"width": 1024, "height": 1024, "steps": 25, "tier": "고성능 GPU"}
    if vram >= 8:
        return {"width": 768, "height": 768, "steps": 20, "tier": "일반 GPU"}
    if vram >= 6:
        return {"width": 512, "height": 768, "steps": 18, "tier": "보급형 GPU"}
    if ram >= 24:
        return {"width": 512, "height": 512, "steps": 12, "tier": "저메모리 GPU / 제한 모드"}
    return {"width": 512, "height": 512, "steps": 8, "tier": "실행 제한 권고"}


def recommended_qwen_settings(hardware):
    """Qwen-Image-2512 needs a much larger memory budget than SDXL."""
    vram = hardware.get("vram_gb", 0)
    ram = hardware.get("ram_gb", 0)
    if vram >= 20 and ram >= 32:
        return {"width": 1024, "height": 1024, "steps": 20, "tier": "Qwen 고성능"}
    if vram >= 16 and ram >= 32:
        return {"width": 768, "height": 1024, "steps": 16, "tier": "Qwen 권장"}
    if vram >= 12 and ram >= 32:
        return {"width": 768, "height": 768, "steps": 12, "tier": "Qwen 제한"}
    return {"width": 512, "height": 512, "steps": 8, "tier": "Qwen 실행 비권장"}



class ModelDownloadWorker(QThread):
    progress = Signal(str, int)
    finished_download = Signal(bool, str)

    SPECS = {
        "sdxl": [
            ("sd_xl_base_1.0.safetensors",
             "https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/resolve/main/sd_xl_base_1.0.safetensors?download=true",
             6_000_000_000),
        ],
        "qwen": [
            ("qwen-image-2512-Q3_K_M.gguf",
             "https://huggingface.co/unsloth/Qwen-Image-2512-GGUF/resolve/main/qwen-image-2512-Q3_K_M.gguf?download=true",
             8_500_000_000),
            ("qwen/Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf",
             "https://huggingface.co/ggml-org/Qwen2.5-VL-7B-Instruct-GGUF/resolve/main/Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf?download=true",
             4_000_000_000),
            ("qwen/qwen_image_vae.safetensors",
             "https://huggingface.co/Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/vae/qwen_image_vae.safetensors?download=true",
             200_000_000),
        ],
    }

    def __init__(self, model_key):
        super().__init__()
        self.model_key = model_key
        self.cancel_event = threading.Event()

    def cancel(self):
        self.cancel_event.set()

    def run(self):
        import urllib.request
        try:
            for relative, url, minimum in self.SPECS[self.model_key]:
                if self.cancel_event.is_set():
                    self.finished_download.emit(False, "다운로드가 취소되었습니다.")
                    return
                target = MODELS / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.is_file() and target.stat().st_size >= minimum:
                    continue
                partial = target.with_name(target.name + ".part")
                offset = partial.stat().st_size if partial.exists() else 0
                headers = {"User-Agent": "Local-Image-Lab/1.0"}
                if offset:
                    headers["Range"] = "bytes=" + str(offset) + "-"
                request = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(request, timeout=60) as response:
                    if offset and response.status != 206:
                        offset = 0
                        partial.unlink(missing_ok=True)
                    length = int(response.headers.get("Content-Length", "0") or 0)
                    total = max(minimum, offset + length)
                    received = offset
                    with open(partial, "ab" if offset else "wb") as stream:
                        while True:
                            if self.cancel_event.is_set():
                                self.finished_download.emit(False, "다운로드가 취소되었습니다. 다음 시도에서 이어받기를 시도합니다.")
                                return
                            chunk = response.read(1024 * 1024)
                            if not chunk:
                                break
                            stream.write(chunk)
                            received += len(chunk)
                            self.progress.emit(target.name + " 다운로드 중…", min(100, int(received * 100 / total)))
                if partial.stat().st_size < minimum:
                    raise RuntimeError(target.name + " 다운로드가 불완전합니다.")
                partial.replace(target)
            self.finished_download.emit(True, "모델 다운로드 완료")
        except Exception as exc:
            self.finished_download.emit(False, "모델 다운로드 실패: " + str(exc))


class GenerateWorker(QThread):
    progress = Signal(str)
    finished_image = Signal(bool, str)
    def __init__(self, model: Path, prompt: str, negative: str, width: int, height: int,
                 steps: int, cfg: float, seed: int, source: Path | None = None, strength: float = .65):
        super().__init__()
        self.model, self.prompt, self.negative = model, prompt, negative
        self.width, self.height, self.steps, self.cfg, self.seed = width, height, steps, cfg, seed
        self.source, self.strength = source, strength
        self.cancel_event = threading.Event()
        self.process = None
    def cancel(self):
        self.cancel_event.set()
        if self.process and self.process.poll() is None:
            try: self.process.terminate()
            except OSError: pass
    def run(self):
        exe = engine_path()
        if not exe:
            self.finished_image.emit(False, "이미지 생성 엔진을 찾을 수 없습니다. 설치 패키지를 다시 확인하세요.")
            return
        if not self.model.is_file():
            self.finished_image.emit(False, "모델 파일을 선택하세요.")
            return
        stamp = time.strftime("%Y%m%d-%H%M%S")
        out = OUTPUTS / f"image-{stamp}-{secrets.randbelow(99999):05d}.png"
        is_qwen = "qwen-image-2512" in self.model.name.lower()
        if is_qwen:
            qwen_dir = MODELS / "qwen"
            vae = qwen_dir / "qwen_image_vae.safetensors"
            llm = qwen_dir / "Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf"
            missing = [str(p.name) for p in (vae, llm) if not p.is_file()]
            if missing:
                self.finished_image.emit(False, "Qwen 모델 구성 파일이 없습니다: " + ", ".join(missing))
                return
            if self.source:
                self.finished_image.emit(False, "현재 동봉 예정인 Qwen-Image-2512는 텍스트→이미지 생성용입니다. 이미지 수정은 SDXL 모델을 선택하세요.")
                return
            args = [str(exe), "--diffusion-model", str(self.model), "--vae", str(vae),
                    "--llm", str(llm), "-p", self.prompt, "-o", str(out),
                    "-W", str(self.width), "-H", str(self.height), "--steps", str(self.steps),
                    "--cfg-scale", str(self.cfg), "--sampling-method", "euler", "--flow-shift", "3",
                    "--seed", str(self.seed if self.seed >= 0 else -1)]
            qwen_hardware = detect_hardware()
            if qwen_hardware.get("vram_gb", 0) < 20:
                args.append("--offload-to-cpu")
        else:
            args = [str(exe), "-m", str(self.model), "-p", self.prompt, "-o", str(out),
                    "-W", str(self.width), "-H", str(self.height), "--steps", str(self.steps),
                    "--cfg-scale", str(self.cfg), "--seed", str(self.seed if self.seed >= 0 else -1)]
            if self.negative.strip(): args += ["-n", self.negative.strip()]
            if self.source:
                args += ["-r", str(self.source)]
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        try:
            self.process = subprocess.Popen(args, cwd=str(exe.parent), env=env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            assert self.process.stdout is not None
            tail = []
            for line in self.process.stdout:
                if self.cancel_event.is_set():
                    self.cancel()
                    self.finished_image.emit(False, "생성이 취소되었습니다.")
                    return
                line = line.strip()
                if line:
                    tail.append(line)
                    del tail[:-12]
                    self.progress.emit(line[-180:])
            code = self.process.wait()
            if code == 0 and out.exists() and out.stat().st_size:
                self.finished_image.emit(True, str(out))
            else:
                self.finished_image.emit(False, "생성 실패: " + (tail[-1] if tail else f"종료 코드 {code}"))
        except Exception as exc:
            self.finished_image.emit(False, str(exc))

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Local Image Lab")
        self.resize(1240, 820)
        self.setMinimumSize(900, 620)
        self.worker = None
        self.download_worker = None
        self.model_key = None
        self.source_image = None
        self.current_image = None
        self.model_path = None
        self.hardware = detect_hardware()
        self.build_ui()
        self.refresh_models()
        self.refresh_library()
    def build_ui(self):
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(226)
        sl = QVBoxLayout(sidebar)
        sl.setContentsMargins(18, 20, 18, 18)
        brand = QLabel("Local Image Lab")
        brand.setObjectName("Brand")
        sl.addWidget(brand)
        sub = QLabel("by Local AI Studio")
        sub.setObjectName("Muted")
        sl.addWidget(sub)
        sl.addSpacing(26)
        sl.addWidget(QLabel("작업"))
        self.new_btn = QPushButton("＋  새 이미지 생성")
        self.new_btn.clicked.connect(self.reset_editor)
        sl.addWidget(self.new_btn)
        self.edit_btn = QPushButton("▧  이미지 수정")
        self.edit_btn.clicked.connect(self.choose_source)
        sl.addWidget(self.edit_btn)
        sl.addSpacing(20)
        sl.addWidget(QLabel("라이브러리"))
        self.library = QListWidget()
        self.library.itemClicked.connect(self.select_library_image)
        sl.addWidget(self.library, 1)
        sl.addWidget(QLabel("모델"))
        self.model_combo = QComboBox()
        self.model_combo.currentIndexChanged.connect(self.model_changed)
        sl.addWidget(self.model_combo)
        model_row = QHBoxLayout()
        add_model = QPushButton("모델 파일 추가")
        add_model.clicked.connect(self.add_model)
        refresh = QPushButton("↻")
        refresh.setFixedWidth(38)
        refresh.clicked.connect(self.refresh_models)
        model_row.addWidget(add_model, 1)
        model_row.addWidget(refresh)
        sl.addLayout(model_row)
        layout.addWidget(sidebar)
        main = QVBoxLayout()
        main.setSpacing(12)
        header = QHBoxLayout()
        title = QLabel("이미지 스튜디오")
        title.setObjectName("Title")
        header.addWidget(title)
        header.addStretch(1)
        self.status = QLabel("로컬 이미지 생성")
        self.status.setObjectName("Muted")
        header.addWidget(self.status)
        main.addLayout(header)
        self.hardware_label = QLabel(self.hardware_text())
        self.hardware_label.setObjectName("Muted")
        self.hardware_label.setWordWrap(True)
        main.addWidget(self.hardware_label)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        preview_card = QFrame()
        preview_card.setObjectName("Card")
        pv = QVBoxLayout(preview_card)
        pv.setContentsMargins(16, 16, 16, 16)
        self.preview = QLabel("생성된 이미지가 여기에 표시됩니다")
        self.preview.setObjectName("Preview")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(360, 360)
        self.preview.setWordWrap(True)
        pv.addWidget(self.preview, 1)
        actions = QHBoxLayout()
        self.edit_current = QPushButton("선택 이미지 수정")
        self.edit_current.clicked.connect(self.use_current_as_source)
        self.save_copy = QPushButton("다른 이름으로 저장")
        self.save_copy.clicked.connect(self.save_current_as)
        actions.addWidget(self.edit_current)
        actions.addWidget(self.save_copy)
        pv.addLayout(actions)
        splitter.addWidget(preview_card)
        controls = QFrame()
        controls.setObjectName("Card")
        cv = QVBoxLayout(controls)
        cv.setContentsMargins(18, 18, 18, 18)
        cv.addWidget(QLabel("프롬프트"))
        self.prompt = QTextEdit()
        self.prompt.setPlaceholderText("만들고 싶은 이미지를 자세히 설명하세요…")
        self.prompt.setMinimumHeight(130)
        cv.addWidget(self.prompt)
        cv.addWidget(QLabel("네거티브 프롬프트"))
        self.negative = QLineEdit()
        self.negative.setPlaceholderText("원하지 않는 요소 (선택)")
        cv.addWidget(self.negative)
        self.source_label = QLabel("시작 이미지: 없음")
        self.source_label.setObjectName("Muted")
        cv.addWidget(self.source_label)
        source_row = QHBoxLayout()
        choose = QPushButton("시작 이미지 선택")
        choose.clicked.connect(self.choose_source)
        clear = QPushButton("해제")
        clear.clicked.connect(self.clear_source)
        source_row.addWidget(choose)
        source_row.addWidget(clear)
        cv.addLayout(source_row)
        form = QGridLayout()
        self.width_box = QComboBox()
        self.width_box.addItems(["512", "768", "1024"])
        self.width_box.setCurrentText("1024")
        self.height_box = QComboBox()
        self.height_box.addItems(["512", "768", "1024"])
        self.height_box.setCurrentText("1024")
        self.steps = QSpinBox()
        self.steps.setRange(1, 60)
        self.steps.setValue(25)
        self.cfg = QDoubleSpinBox()
        self.cfg.setRange(0, 20)
        self.cfg.setSingleStep(.5)
        self.cfg.setValue(6)
        self.seed = QSpinBox()
        self.seed.setRange(-1, 2147483647)
        self.seed.setValue(-1)
        self.strength = QDoubleSpinBox()
        self.strength.setRange(.05, 1)
        self.strength.setSingleStep(.05)
        self.strength.setValue(.65)
        fields = [("너비", self.width_box), ("높이", self.height_box), ("스텝", self.steps),
                  ("CFG", self.cfg), ("시드 (-1=랜덤)", self.seed), ("수정 강도", self.strength)]
        for i, (label, widget) in enumerate(fields):
            form.addWidget(QLabel(label), i // 2 * 2, i % 2)
            form.addWidget(widget, i // 2 * 2 + 1, i % 2)
        cv.addLayout(form)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.hide()
        cv.addWidget(self.progress)
        self.log = QLabel("모델을 선택하고 프롬프트를 입력하세요.")
        self.log.setObjectName("Muted")
        self.log.setWordWrap(True)
        cv.addWidget(self.log)
        self.auto_optimize = QPushButton("⚙  PC 사양에 맞게 자동 최적화")
        self.auto_optimize.clicked.connect(self.apply_auto_settings)
        cv.addWidget(self.auto_optimize)
        self.generate_btn = QPushButton("이미지 생성")
        self.generate_btn.setObjectName("Primary")
        self.generate_btn.clicked.connect(self.generate)
        cv.addWidget(self.generate_btn)
        self.cancel_btn = QPushButton("생성 취소")
        self.cancel_btn.clicked.connect(self.cancel_generation)
        self.cancel_btn.hide()
        cv.addWidget(self.cancel_btn)
        cv.addStretch(1)
        splitter.addWidget(controls)
        splitter.setSizes([620, 420])
        main.addWidget(splitter, 1)
        layout.addLayout(main, 1)
    def hardware_text(self):
        vram = f"{self.hardware['vram_gb']:.1f}GB VRAM" if self.hardware.get("vram_gb") else "전용 VRAM 확인 불가"
        return f"PC 감지: {self.hardware['gpu']} · RAM {self.hardware['ram_gb']:.1f}GB · {vram}"
    def apply_auto_settings(self):
        is_qwen = bool(self.model_path and "qwen-image-2512" in self.model_path.name.lower())
        profile = recommended_qwen_settings(self.hardware) if is_qwen else recommended_sdxl_settings(self.hardware)
        self.width_box.setCurrentText(str(profile["width"]))
        self.height_box.setCurrentText(str(profile["height"]))
        self.steps.setValue(profile["steps"])
        self.hardware_label.setText(self.hardware_text() + f"\n자동 설정 적용: {profile['tier']} · {profile['width']}×{profile['height']} · {profile['steps']} steps")
        self.log.setText("PC 사양에 맞는 생성 설정을 적용했습니다.")
    def add_model(self):
        path, _ = QFileDialog.getOpenFileName(self, "모델 파일 선택", str(MODELS), "모델 (*.safetensors *.ckpt *.gguf)")
        if path:
            src = Path(path)
            dest = MODELS / src.name
            try:
                if src.resolve() != dest.resolve():
                    import shutil
                    shutil.copy2(src, dest)
                self.refresh_models()
                self.model_combo.setCurrentText(dest.name)
            except OSError as exc:
                QMessageBox.warning(self, "모델 추가 실패", str(exc))
    def refresh_models(self):
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        sdxl = MODELS / "sd_xl_base_1.0.safetensors"
        qwen = MODELS / "qwen-image-2512-Q3_K_M.gguf"
        self.model_combo.addItem("SDXL Base 1.0" + ("" if sdxl.is_file() else " · 첫 생성 시 다운로드"), "sdxl")
        self.model_combo.addItem("Qwen-Image-2512" + ("" if qwen.is_file() else " · 첫 생성 시 다운로드"), "qwen")
        for path in sorted(MODELS.iterdir()):
            if path.is_file() and path.suffix.lower() in {".safetensors", ".ckpt", ".gguf"} and path.name not in {sdxl.name, qwen.name}:
                self.model_combo.addItem(path.name, str(path))
        self.model_combo.setCurrentIndex(0)
        self.model_combo.blockSignals(False)
        self.model_changed()

    def model_changed(self):
        value = self.model_combo.currentData()
        self.model_key = value if value in {"sdxl", "qwen"} else None
        if value == "sdxl":
            self.model_path = MODELS / "sd_xl_base_1.0.safetensors"
        elif value == "qwen":
            self.model_path = MODELS / "qwen-image-2512-Q3_K_M.gguf"
        else:
            self.model_path = Path(value) if value else None
        if hasattr(self, "cfg"):
            self.cfg.setValue(2.5 if self.model_key == "qwen" or (self.model_path and "qwen-image-2512" in self.model_path.name.lower()) else 6.0)
        if hasattr(self, "hardware_label"):
            self.apply_auto_settings()
    def choose_source(self):
        path, _ = QFileDialog.getOpenFileName(self, "수정할 이미지 선택", str(OUTPUTS), "이미지 (*.png *.jpg *.jpeg *.webp)")
        if path:
            self.source_image = Path(path)
            self.source_label.setText("시작 이미지: " + self.source_image.name)
            self.status.setText("이미지 수정 모드")
    def clear_source(self):
        self.source_image = None
        self.source_label.setText("시작 이미지: 없음")
    def use_current_as_source(self):
        if self.current_image and self.current_image.exists():
            self.source_image = self.current_image
            self.source_label.setText("시작 이미지: " + self.source_image.name)
            self.status.setText("선택한 이미지를 수정할 준비가 됐습니다.")
    def reset_editor(self):
        self.clear_source()
        self.prompt.clear()
        self.negative.clear()
        self.status.setText("새 이미지 생성")
    def generate(self):
        if self.worker and self.worker.isRunning(): return
        if not self.model_path:
            QMessageBox.information(self, "모델 필요", "사용할 모델을 선택하세요.")
            return
        prompt = self.prompt.toPlainText().strip()
        if not prompt:
            QMessageBox.information(self, "프롬프트 필요", "이미지 설명을 입력하세요.")
            return
        profile = recommended_sdxl_settings(self.hardware)
        is_qwen = "qwen-image-2512" in self.model_path.name.lower()
        if is_qwen:
            qwen_profile = recommended_qwen_settings(self.hardware)
            self.width_box.setCurrentText(str(qwen_profile["width"]))
            self.height_box.setCurrentText(str(qwen_profile["height"]))
            self.steps.setValue(qwen_profile["steps"])
            if qwen_profile["tier"] == "Qwen 실행 비권장":
                answer = QMessageBox.warning(self, "Qwen 모델 실행 부담",
                    "Qwen-Image-2512는 약 9GB의 확산 모델과 약 4.7GB의 텍스트 인코더, VAE를 함께 사용합니다. 현재 PC에서는 매우 느리거나 메모리 부족으로 실패할 수 있습니다. 계속할까요?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel)
                if answer != QMessageBox.StandardButton.Yes:
                    return
        if not is_qwen and profile["tier"] == "실행 제한 권고":
            answer = QMessageBox.warning(self, "하드웨어 성능 부족",
                "감지된 GPU 메모리와 시스템 RAM이 낮아 이미지 생성이 매우 오래 걸리거나 실패할 수 있습니다.\n현재 설정으로 계속할까요?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Yes:
                return
        if self.model_key and not self._model_files_ready():
            self._start_model_download()
            return
        self._start_generation()

    def _model_files_ready(self):
        if self.model_key == "sdxl":
            return (MODELS / "sd_xl_base_1.0.safetensors").is_file()
        if self.model_key == "qwen":
            return all(p.is_file() for p in (
                MODELS / "qwen-image-2512-Q3_K_M.gguf",
                MODELS / "qwen" / "Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf",
                MODELS / "qwen" / "qwen_image_vae.safetensors"))
        return bool(self.model_path and self.model_path.is_file())

    def _start_model_download(self):
        name = "Qwen-Image-2512" if self.model_key == "qwen" else "SDXL Base 1.0"
        size = "약 14GB" if self.model_key == "qwen" else "약 7GB"
        answer = QMessageBox.warning(self, "첫 모델 다운로드",
            f"{name} 모델이 없습니다. 첫 다운로드 용량은 {size}입니다. 인터넷 연결과 충분한 저장 공간이 필요합니다. 계속할까요?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Yes)
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.generate_btn.setEnabled(False)
        self.cancel_btn.show()
        self.progress.show()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.log.setText(name + " 모델 다운로드 준비 중…")
        self.download_worker = ModelDownloadWorker(self.model_key)
        self.download_worker.progress.connect(self.on_download_progress)
        self.download_worker.finished_download.connect(self.on_download_finished)
        self.download_worker.start()

    def on_download_progress(self, message, percent):
        self.log.setText(message)
        self.progress.setRange(0, 100)
        self.progress.setValue(percent)

    def on_download_finished(self, ok, message):
        self.cancel_btn.hide()
        self.progress.hide()
        self.generate_btn.setEnabled(True)
        self.download_worker = None
        if not ok:
            self.log.setText(message)
            if "취소" not in message:
                QMessageBox.warning(self, "모델 다운로드", message)
            return
        selected_key = self.model_key
        self.refresh_models()
        index = self.model_combo.findData(selected_key)
        if index >= 0:
            self.model_combo.setCurrentIndex(index)
        self.log.setText("모델 다운로드 완료. 생성을 시작합니다…")
        self._start_generation()

    def _start_generation(self):
        if self.model_key == "sdxl":
            self.model_path = MODELS / "sd_xl_base_1.0.safetensors"
        elif self.model_key == "qwen":
            self.model_path = MODELS / "qwen-image-2512-Q3_K_M.gguf"
        prompt = self.prompt.toPlainText().strip()
        self.worker = GenerateWorker(self.model_path, prompt, self.negative.text(),
            int(self.width_box.currentText()), int(self.height_box.currentText()),
            self.steps.value(), self.cfg.value(), self.seed.value(), self.source_image, self.strength.value())
        self.worker.progress.connect(self.on_progress)
        self.worker.finished_image.connect(self.on_finished)
        self.generate_btn.setEnabled(False)
        self.cancel_btn.show()
        self.progress.show()
        self.progress.setRange(0, 0)
        self.log.setText("모델 로딩 및 이미지 생성 중…")
        self.worker.start()
    def on_progress(self, message):
        self.log.setText(message)
    def on_finished(self, ok, result):
        self.generate_btn.setEnabled(True)
        self.cancel_btn.hide()
        self.progress.hide()
        if ok:
            self.current_image = Path(result)
            self.show_image(self.current_image)
            self.refresh_library()
            self.status.setText("이미지 생성 완료")
            self.log.setText(self.current_image.name)
        else:
            self.status.setText("생성 종료")
            self.log.setText(result)
            if "취소" not in result:
                QMessageBox.warning(self, "이미지 생성", result)
    def cancel_generation(self):
        if self.download_worker and self.download_worker.isRunning():
            self.download_worker.cancel()
            self.log.setText("모델 다운로드 취소 요청 중…")
        elif self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.log.setText("생성 취소 요청 중…")
    def show_image(self, path: Path):
        pix = QPixmap(str(path))
        if not pix.isNull():
            self.preview.setPixmap(pix.scaled(self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            self.preview.setText("")
            self.current_image = path
    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.current_image and self.current_image.exists():
            self.show_image(self.current_image)
    def refresh_library(self):
        self.library.clear()
        for path in sorted(OUTPUTS.glob("image-*"), key=lambda p:p.stat().st_mtime if p.exists() else 0, reverse=True):
            if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}: continue
            item = QListWidgetItem(path.name)
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            self.library.addItem(item)
    def select_library_image(self, item):
        path = Path(item.data(Qt.ItemDataRole.UserRole))
        if path.exists():
            self.current_image = path
            self.show_image(path)
            self.status.setText("라이브러리 이미지 선택")
    def save_current_as(self):
        if not self.current_image or not self.current_image.exists(): return
        path, _ = QFileDialog.getSaveFileName(self, "이미지 저장", self.current_image.name, "PNG (*.png);;JPEG (*.jpg)")
        if path:
            import shutil
            shutil.copy2(self.current_image, path)
    def closeEvent(self, event):
        if self.download_worker and self.download_worker.isRunning():
            self.download_worker.cancel()
            self.download_worker.wait(2500)
            if self.download_worker.isRunning():
                QMessageBox.warning(self, "다운로드 종료 대기", "모델 다운로드가 종료될 때까지 기다려 주세요.")
                event.ignore()
                return
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(2500)
            if self.worker.isRunning():
                QMessageBox.warning(self, "종료 대기", "이미지 생성 작업이 종료될 때까지 기다려 주세요.")
                event.ignore()
                return
        event.accept()

def apply_style(app):
    app.setStyleSheet("""
    * { font-family: 'Segoe UI', 'Malgun Gothic'; font-size: 10pt; color: #e6e9ef; }
    QMainWindow, QWidget#Root { background: #111318; }
    QFrame#Sidebar { background: #191c22; border: 1px solid #2b303a; border-radius: 16px; }
    QFrame#Card { background: #191c22; border: 1px solid #2b303a; border-radius: 16px; }
    QLabel#Brand { font-size: 17pt; font-weight: 700; }
    QLabel#Title { font-size: 18pt; font-weight: 650; }
    QLabel#Muted { color: #9099a8; }
    QLabel#Preview { background: #15181e; border: 1px dashed #3a414d; border-radius: 12px; color: #9099a8; }
    QTextEdit, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox { background: #21252d; border: 1px solid #2b303a; border-radius: 10px; padding: 8px; selection-background-color: #6b8cff; }
    QPushButton { background: #292e38; border: 0; border-radius: 10px; padding: 9px 12px; }
    QPushButton:hover { background: #343b48; }
    QPushButton#Primary { background: #6b8cff; color: white; font-weight: 650; padding: 12px; }
    QPushButton#Primary:hover { background: #839eff; }
    QPushButton:disabled { color: #777f8d; }
    QListWidget { background: transparent; border: 0; }
    QListWidget::item { padding: 7px; border-radius: 7px; }
    QListWidget::item:selected { background: #292e38; }
    QProgressBar { background: #292e38; border: 0; border-radius: 4px; height: 7px; }
    QProgressBar::chunk { background: #6b8cff; border-radius: 4px; }
    QSplitter::handle { background: transparent; width: 8px; }
    QScrollBar:vertical { background: transparent; width: 10px; }
    QScrollBar::handle:vertical { background: #3a414d; border-radius: 5px; }
    """)
if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName("Local Image Lab")
    apply_style(app)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
