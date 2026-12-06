from __future__ import annotations

import shutil
import sqlite3
import sys
import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
    QStackedWidget, QVBoxLayout, QWidget,
)

from engine_runtime import (
    DATA, MODEL_DIR, ChatWorker, EngineStartWorker, HuggingFaceCatalogWorker,
    LocalEngine, ModelDownloadWorker, list_local_models, list_local_projectors,
    prepare_storage,
)
from agent_runtime import ApprovalRequest, AgentWorker, WORKSPACE
from vision_runtime import ScreenCaptureOverlay, import_image

DARK = """
QWidget{background:#191a1d;color:#e8e9ed;font:10pt 'Segoe UI';}
QFrame#Top{background:#202226;border-bottom:1px solid #35373c;}
QFrame#Drawer{background:#202226;border-right:1px solid #383a40;}
QFrame#Composer,QFrame#BubbleAssistant{background:#25272c;border:1px solid #383a40;border-radius:12px;}
QFrame#BubbleUser{background:#304c87;border-radius:12px;}
QPushButton{background:#2a2d33;border:1px solid #41444c;border-radius:8px;padding:8px 12px;}
QPushButton:hover{background:#353941;} QPushButton#Primary{background:#3e65b7;border:0;color:white;font-weight:600;}
QPushButton#Nav{border:0;text-align:left;background:transparent;padding:10px;} QPushButton#Nav:hover{background:#30333a;}
QLineEdit,QPlainTextEdit,QComboBox,QListWidget{background:#202226;border:1px solid #41444c;border-radius:8px;padding:8px;}
QLabel#Muted{color:#a5a9b3;} QLabel#Title{font-size:16pt;font-weight:650;}
QScrollArea{border:0;background:transparent;} QProgressBar{border:1px solid #41444c;border-radius:5px;text-align:center;}
QProgressBar::chunk{background:#557fda;border-radius:4px;}
"""
LIGHT = """
QWidget{background:#f5f6f8;color:#202228;font:10pt 'Segoe UI';}
QFrame#Top{background:#ffffff;border-bottom:1px solid #d9dce2;}
QFrame#Drawer{background:#ffffff;border-right:1px solid #d9dce2;}
QFrame#Composer,QFrame#BubbleAssistant{background:#ffffff;border:1px solid #d9dce2;border-radius:12px;}
QFrame#BubbleUser{background:#dce8ff;border-radius:12px;}
QPushButton{background:#ffffff;border:1px solid #d5d8df;border-radius:8px;padding:8px 12px;}
QPushButton:hover{background:#eef1f6;} QPushButton#Primary{background:#3167c8;border:0;color:white;font-weight:600;}
QPushButton#Nav{border:0;text-align:left;background:transparent;padding:10px;} QPushButton#Nav:hover{background:#edf0f5;}
QLineEdit,QPlainTextEdit,QComboBox,QListWidget{background:#ffffff;border:1px solid #d5d8df;border-radius:8px;padding:8px;}
QLabel#Muted{color:#687080;} QLabel#Title{font-size:16pt;font-weight:650;}
QScrollArea{border:0;background:transparent;} QProgressBar{border:1px solid #d5d8df;border-radius:5px;text-align:center;}
QProgressBar::chunk{background:#4c79cf;border-radius:4px;}
"""


def connect_db() -> sqlite3.Connection:
    db = sqlite3.connect(DATA / "studio.sqlite3", check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA journal_mode=DELETE")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS chats(
            id INTEGER PRIMARY KEY, title TEXT NOT NULL,
            model TEXT NOT NULL DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS messages(
            id INTEGER PRIMARY KEY,
            chat_id INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
            role TEXT NOT NULL, content TEXT NOT NULL, created REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS ix_messages_chat ON messages(chat_id,id);
        CREATE TABLE IF NOT EXISTS message_attachments(
            id INTEGER PRIMARY KEY,
            message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
            file_path TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
    """)
    db.commit()
    return db


class MainWindow(QMainWindow):
    def __init__(self, db: sqlite3.Connection, engine: LocalEngine):
        super().__init__()
        self.db = db
        self.engine = engine
        self.chat_id = None
        self.model = ""
        self.answer = ""
        self.worker = None
        self.download_worker = None
        self.catalog_worker = None
        self.engine_worker = None
        self.pending_attachments = []
        self.capture_overlay = None
        self.setWindowTitle("Local AI Studio")
        self.resize(1080, 740)
        self.setMinimumSize(780, 520)
        self.theme = self.setting("theme", "dark")
        self.build()
        self.apply_theme()
        self.refresh_chats()
        self.refresh_models()
        self.show_welcome()

    def import_project_folder(self) -> None:
        source_text = QFileDialog.getExistingDirectory(self, "가져올 프로젝트 폴더 선택")
        if not source_text:
            return
        source = Path(source_text).resolve()
        if not source.is_dir():
            QMessageBox.warning(self, "프로젝트 가져오기", "선택한 폴더를 찾을 수 없습니다.")
            return
        ignored = {".git", "node_modules", ".venv", "__pycache__", "dist", "build", ".next", ".cache"}
        files = []
        total_bytes = 0
        for item in source.rglob("*"):
            relative = item.relative_to(source)
            if item.is_symlink() or any(part in ignored for part in relative.parts):
                continue
            if item.is_file():
                total_bytes += item.stat().st_size
                files.append((item, relative))
                if len(files) > 5000 or total_bytes > 512 * 1024 * 1024:
                    QMessageBox.warning(
                        self, "프로젝트 가져오기",
                        "프로젝트가 너무 큽니다. 최대 5,000개 파일, 전체 512MB까지 가져올 수 있습니다.",
                    )
                    return
        safe_name = "".join(
            char if char.isalnum() or char in "._- " else "_"
            for char in source.name
        ).strip().replace(" ", "_") or "project"
        destination = WORKSPACE / safe_name
        if destination.exists():
            destination = WORKSPACE / f"{safe_name}_{time.strftime('%Y%m%d_%H%M%S')}"
        try:
            destination.mkdir(parents=True, exist_ok=False)
            for original, relative in files:
                target = destination / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(original, target)
            QMessageBox.information(
                self, "프로젝트 가져오기",
                f"{len(files)}개 파일을 앱 내부 작업공간으로 복사했습니다.\n{destination}",
            )
        except Exception as exc:
            shutil.rmtree(destination, ignore_errors=True)
            QMessageBox.critical(self, "프로젝트 가져오기", str(exc))

    def setting(self, key: str, default: str) -> str:
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def build(self) -> None:
        base = QWidget()
        self.setCentralWidget(base)
        root = QVBoxLayout(base)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        top = QFrame()
        top.setObjectName("Top")
        top_row = QHBoxLayout(top)
        top_row.setContentsMargins(14, 8, 14, 8)
        menu = QPushButton("☰")
        menu.setFixedSize(38, 36)
        menu.clicked.connect(self.drawer_open)
        top_row.addWidget(menu)
        brand = QLabel("✳  Local AI Studio")
        brand.setStyleSheet("font-weight:650;font-size:12pt")
        top_row.addWidget(brand)
        top_row.addStretch(1)
        self.model_box = QComboBox()
        self.model_box.setMinimumWidth(210)
        self.model_box.currentTextChanged.connect(self.set_model)
        top_row.addWidget(self.model_box)
        self.status = QLabel("○ 모델 미선택")
        self.status.setObjectName("Muted")
        top_row.addWidget(self.status)
        root.addWidget(top)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        self.chat_page_widget = self.chat_page()
        self.model_page = self.models_page()
        self.settings_page = self.settings_screen()
        self.stack.addWidget(self.chat_page_widget)
        self.stack.addWidget(self.model_page)
        self.stack.addWidget(self.settings_page)

        self.scrim = QFrame(base)
        self.scrim.setStyleSheet("background:rgba(0,0,0,145)")
        self.scrim.hide()
        self.scrim.mousePressEvent = lambda event: self.drawer_close()
        self.drawer = QFrame(base)
        self.drawer.setObjectName("Drawer")
        self.drawer.setFixedWidth(270)
        self.drawer.hide()
        drawer_layout = QVBoxLayout(self.drawer)
        drawer_layout.setContentsMargins(14, 14, 14, 14)
        drawer_layout.setSpacing(7)
        row = QHBoxLayout()
        mark = QLabel("✳")
        mark.setStyleSheet("font-size:20pt;color:#6188ef")
        row.addWidget(mark)
        title = QLabel("Local AI Studio")
        title.setStyleSheet("font-weight:650;font-size:12pt")
        row.addWidget(title)
        row.addStretch(1)
        close = QPushButton("×")
        close.clicked.connect(self.drawer_close)
        row.addWidget(close)
        drawer_layout.addLayout(row)
        new_chat = QPushButton("＋  새 대화")
        new_chat.setObjectName("Primary")
        new_chat.clicked.connect(lambda: (self.new_chat(), self.drawer_close()))
        drawer_layout.addWidget(new_chat)
        for key, label in (("chat", "대화"), ("models", "모델 관리"), ("settings", "설정")):
            button = QPushButton(label)
            button.setObjectName("Nav")
            button.clicked.connect(lambda checked=False, target=key: self.navigate(target))
            drawer_layout.addWidget(button)
        drawer_layout.addWidget(QLabel("최근 대화"))
        self.history = QListWidget()
        self.history.itemClicked.connect(self.open_chat)
        drawer_layout.addWidget(self.history, 1)

    def chat_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(26, 18, 26, 16)
        header = QHBoxLayout()
        self.chat_title = QLabel("새 대화")
        self.chat_title.setObjectName("Title")
        header.addWidget(self.chat_title)
        header.addStretch(1)
        delete = QPushButton("대화 삭제")
        delete.clicked.connect(self.delete_chat)
        header.addWidget(delete)
        layout.addLayout(header)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.message_root = QWidget()
        self.messages = QVBoxLayout(self.message_root)
        self.messages.addStretch(1)
        self.scroll.setWidget(self.message_root)
        layout.addWidget(self.scroll, 1)

        composer = QFrame()
        composer.setObjectName("Composer")
        composer_layout = QVBoxLayout(composer)
        composer_layout.setContentsMargins(10, 8, 10, 8)
        attachment_bar = QHBoxLayout()
        self.attach_button = QPushButton("이미지 첨부")
        self.attach_button.clicked.connect(self.attach_image)
        attachment_bar.addWidget(self.attach_button)
        self.capture_button = QPushButton("화면 영역 캡처")
        self.capture_button.clicked.connect(self.capture_screen)
        attachment_bar.addWidget(self.capture_button)
        self.clear_attachments_button = QPushButton("첨부 비우기")
        self.clear_attachments_button.clicked.connect(self.clear_pending_attachments)
        attachment_bar.addWidget(self.clear_attachments_button)
        self.attachment_info = QLabel("이미지 없음")
        self.attachment_info.setObjectName("Muted")
        attachment_bar.addWidget(self.attachment_info, 1)
        self.agent_mode = QCheckBox("에이전트 모드")
        self.agent_mode.setToolTip("작업공간 파일과 로컬 메모리 도구를 사용합니다. 변경 작업은 매번 확인을 받습니다.")
        attachment_bar.addWidget(self.agent_mode)
        composer_layout.addLayout(attachment_bar)
        message_row = QHBoxLayout()
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("메시지를 입력하세요 · Enter 전송 / Shift+Enter 줄바꿈")
        self.input.setFixedHeight(74)
        self.input.installEventFilter(self)
        message_row.addWidget(self.input, 1)
        self.send = QPushButton("↑")
        self.send.setObjectName("Primary")
        self.send.setFixedSize(44, 42)
        self.send.clicked.connect(self.send_message)
        message_row.addWidget(self.send)
        composer_layout.addLayout(message_row)
        layout.addWidget(composer)
        return page

    def models_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 22, 28, 22)
        heading = QLabel("모델 관리")
        heading.setObjectName("Title")
        layout.addWidget(heading)
        layout.addWidget(QLabel("Hugging Face의 GGUF 모델을 앱 폴더에 직접 다운로드합니다."))

        repo_row = QHBoxLayout()
        self.repo_input = QLineEdit()
        self.repo_input.setPlaceholderText("저장소 ID · 예: ggml-org/gemma-3-1b-it-GGUF")
        repo_row.addWidget(self.repo_input, 1)
        self.find_models_button = QPushButton("모델 목록 불러오기")
        self.find_models_button.clicked.connect(self.fetch_model_catalog)
        repo_row.addWidget(self.find_models_button)
        layout.addLayout(repo_row)

        file_row = QHBoxLayout()
        self.remote_files = QComboBox()
        self.remote_files.setMinimumWidth(300)
        file_row.addWidget(self.remote_files, 1)
        self.download_button = QPushButton("선택 파일 다운로드")
        self.download_button.clicked.connect(self.download_model)
        file_row.addWidget(self.download_button)
        layout.addLayout(file_row)

        projector_row = QHBoxLayout()
        projector_row.addWidget(QLabel("비전 인코더(mmproj)"))
        self.projector_box = QComboBox()
        self.projector_box.addItem("사용 안 함", "")
        projector_row.addWidget(self.projector_box, 1)
        self.projector_box.currentIndexChanged.connect(self.projector_changed)
        self.delete_projector_button = QPushButton("선택 삭제")
        self.delete_projector_button.clicked.connect(self.delete_projector)
        projector_row.addWidget(self.delete_projector_button)
        layout.addLayout(projector_row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.progress_text = QLabel("다운로드는 선택한 모델에 대해서만 시작됩니다.")
        layout.addWidget(self.progress_text)

        layout.addWidget(QLabel("앱 폴더에 저장된 텍스트·비전 모델"))
        self.model_list = QListWidget()
        layout.addWidget(self.model_list, 1)
        controls = QHBoxLayout()
        for label, callback in (
            ("선택 모델 사용", self.use_model),
            ("선택 모델 삭제", self.delete_model),
            ("목록 새로고침", self.refresh_models),
        ):
            button = QPushButton(label)
            button.clicked.connect(callback)
            controls.addWidget(button)
        layout.addLayout(controls)

        engine_row = QHBoxLayout()
        self.engine_text = QLabel("실행 엔진 대기 중")
        engine_row.addWidget(self.engine_text, 1)
        self.connect_button = QPushButton("선택 모델 실행")
        self.connect_button.setObjectName("Primary")
        self.connect_button.clicked.connect(self.connect_engine)
        engine_row.addWidget(self.connect_button)
        layout.addLayout(engine_row)
        return page

    def settings_screen(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 22, 28, 22)
        heading = QLabel("설정")
        heading.setObjectName("Title")
        layout.addWidget(heading)
        theme_row = QHBoxLayout()
        theme_row.addWidget(QLabel("화면 테마"))
        self.theme_box = QComboBox()
        self.theme_box.addItem("다크", "dark")
        self.theme_box.addItem("라이트", "light")
        self.theme_box.setCurrentIndex(0 if self.theme == "dark" else 1)
        self.theme_box.currentIndexChanged.connect(self.change_theme)
        theme_row.addWidget(self.theme_box)
        layout.addLayout(theme_row)
        layout.addWidget(QLabel(f"모든 앱 데이터 저장 위치: {DATA}"))
        layout.addWidget(QLabel(f"에이전트 작업공간: {WORKSPACE}"))
        import_project = QPushButton("프로젝트 폴더를 작업공간으로 가져오기")
        import_project.clicked.connect(self.import_project_folder)
        layout.addWidget(import_project)
        reset = QPushButton("앱 데이터 전체 삭제")
        reset.clicked.connect(self.reset_data)
        layout.addWidget(reset)
        layout.addStretch(1)
        return page

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.scrim.isVisible():
            self.scrim.setGeometry(self.centralWidget().rect())
        if self.drawer.isVisible():
            self.drawer.setGeometry(0, 0, self.drawer.width(), self.centralWidget().height())

    def drawer_open(self) -> None:
        self.scrim.setGeometry(self.centralWidget().rect())
        self.scrim.show()
        self.drawer.setGeometry(0, 0, self.drawer.width(), self.centralWidget().height())
        self.drawer.show()
        self.scrim.raise_()
        self.drawer.raise_()

    def drawer_close(self) -> None:
        self.drawer.hide()
        self.scrim.hide()

    def navigate(self, key: str) -> None:
        pages = {"chat": self.chat_page_widget, "models": self.model_page, "settings": self.settings_page}
        self.stack.setCurrentWidget(pages[key])
        self.drawer_close()
        if key == "models":
            self.refresh_models()

    def apply_theme(self) -> None:
        QApplication.instance().setStyleSheet(DARK if self.theme == "dark" else LIGHT)

    def change_theme(self) -> None:
        self.theme = self.theme_box.currentData()
        self.db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", ("theme", self.theme))
        self.db.commit()
        self.apply_theme()

    def set_model(self, name: str) -> None:
        if name == self.model:
            return
        self.model = name
        if self.engine.is_running() and self.engine.model_path and self.engine.model_path.name != name:
            self.engine.stop()
            self.status.setText("○ 모델 변경 · 다시 실행 필요")
            self.engine_text.setText("모델이 변경되어 엔진이 중지됐습니다.")
        if self.chat_id:
            self.db.execute("UPDATE chats SET model=?,updated=? WHERE id=?", (name, time.time(), self.chat_id))
            self.db.commit()

    def refresh_models(self) -> None:
        local_models = list_local_models()
        local_projectors = list_local_projectors()
        previous = self.model
        selected_projector = self.projector_box.currentData() if hasattr(self, "projector_box") else ""
        self.model_list.clear()
        self.model_box.blockSignals(True)
        self.model_box.clear()
        for model_path in local_models:
            item = QListWidgetItem(model_path.name)
            item.setData(Qt.ItemDataRole.UserRole, model_path.name)
            self.model_list.addItem(item)
            self.model_box.addItem(model_path.name, model_path.name)
        if previous and self.model_box.findData(previous) >= 0:
            self.model_box.setCurrentIndex(self.model_box.findData(previous))
        elif self.model_box.count():
            self.model_box.setCurrentIndex(0)
        self.model_box.blockSignals(False)
        self.model = self.model_box.currentData() or ""
        if hasattr(self, "projector_box"):
            self.projector_box.blockSignals(True)
            self.projector_box.clear()
            self.projector_box.addItem("사용 안 함", "")
            for projector in local_projectors:
                self.projector_box.addItem(projector.name, projector.name)
            if selected_projector and self.projector_box.findData(selected_projector) >= 0:
                self.projector_box.setCurrentIndex(self.projector_box.findData(selected_projector))
            self.projector_box.blockSignals(False)
        if not local_models:
            self.status.setText("○ 모델 미설치")
            self.engine_text.setText("Hugging Face에서 GGUF 모델을 다운로드하세요.")
        elif self.engine.is_running():
            self.status.setText(f"● {self.engine.backend.upper()} 엔진 실행 중")
        else:
            self.status.setText(f"○ 모델 {len(local_models)}개 준비됨 · 비전 인코더 {len(local_projectors)}개")

    def fetch_model_catalog(self) -> None:
        repo = self.repo_input.text().strip()
        if self.catalog_worker and self.catalog_worker.isRunning():
            return
        self.find_models_button.setEnabled(False)
        self.progress_text.setText("Hugging Face 모델 목록을 확인하고 있습니다…")
        self.catalog_worker = HuggingFaceCatalogWorker(repo)
        self.catalog_worker.completed.connect(self.catalog_loaded)
        self.catalog_worker.start()

    def catalog_loaded(self, ok: bool, message: str, files: list) -> None:
        self.find_models_button.setEnabled(True)
        self.remote_files.clear()
        if ok:
            for item in files:
                size = item.get("size")
                suffix = f" · {size / (1024 ** 3):.2f} GB" if isinstance(size, int) else ""
                kind = "비전 인코더" if "mmproj" in item["name"].lower() else "모델"
                self.remote_files.addItem(f"[{kind}] {item['name']}{suffix}", item["name"])
        self.progress_text.setText(message)
        if not ok:
            QMessageBox.warning(self, "모델 목록", message)

    def download_model(self) -> None:
        repo = self.repo_input.text().strip()
        filename = self.remote_files.currentData()
        if not filename:
            QMessageBox.information(self, "모델 다운로드", "먼저 모델 목록을 불러오고 GGUF 파일을 선택하세요.")
            return
        if self.download_worker and self.download_worker.isRunning():
            return
        self.download_button.setEnabled(False)
        self.progress.setValue(0)
        self.progress_text.setText("다운로드를 준비하고 있습니다…")
        self.download_worker = ModelDownloadWorker(repo, filename)
        self.download_worker.progress.connect(self.download_progress)
        self.download_worker.completed.connect(self.download_finished)
        self.download_worker.start()

    def download_progress(self, percent: int, message: str) -> None:
        if percent < 0:
            self.progress.setRange(0, 0)
        else:
            self.progress.setRange(0, 100)
            self.progress.setValue(percent)
        self.progress_text.setText(message)

    def download_finished(self, ok: bool, message: str, path: str) -> None:
        self.download_button.setEnabled(True)
        self.progress.setRange(0, 100)
        if ok:
            self.progress.setValue(100)
            self.progress_text.setText(message)
            self.refresh_models()
        else:
            self.progress_text.setText(message)
            QMessageBox.warning(self, "모델 다운로드", message)

    def use_model(self) -> None:
        item = self.model_list.currentItem()
        if item:
            self.model_box.setCurrentText(item.data(Qt.ItemDataRole.UserRole))
            self.navigate("chat")

    def delete_model(self) -> None:
        item = self.model_list.currentItem()
        if not item:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        answer = QMessageBox.question(
            self, "모델 삭제", f"앱 내부에 저장된 {name} 모델을 삭제할까요?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if self.engine.model_path and self.engine.model_path.name == name:
            self.engine.stop()
        try:
            (MODEL_DIR / name).unlink()
            if self.model == name:
                self.model = ""
            self.refresh_models()
        except OSError as exc:
            QMessageBox.warning(self, "모델 삭제", str(exc))

    def projector_changed(self) -> None:
        selected = self.projector_box.currentData() if hasattr(self, "projector_box") else ""
        if self.engine.is_running():
            current = self.engine.projector_path.name if self.engine.projector_path else ""
            if current != selected:
                self.engine.stop()
                self.status.setText("○ 비전 인코더 변경 · 다시 실행 필요")

    def connect_engine(self) -> None:
        if not self.model:
            QMessageBox.information(self, "실행 엔진", "먼저 GGUF 모델을 다운로드하고 선택하세요.")
            return
        if self.engine_worker and self.engine_worker.isRunning():
            return
        model_path = MODEL_DIR / self.model
        projector_name = self.projector_box.currentData() or ""
        projector_path = MODEL_DIR / projector_name if projector_name else None
        self.connect_button.setEnabled(False)
        self.engine_text.setText("GPU 가속과 모델·비전 인코더를 준비하고 있습니다…")
        self.engine_worker = EngineStartWorker(self.engine, model_path, projector_path)
        self.engine_worker.completed.connect(self.engine_started)
        self.engine_worker.start()

    def engine_started(self, ok: bool, message: str) -> None:
        self.connect_button.setEnabled(True)
        self.engine_text.setText(message)
        if ok:
            self.status.setText(f"● {self.engine.backend.upper()} 엔진 실행 중")
            self.navigate("chat")
        else:
            self.status.setText("○ 엔진 시작 실패")
            QMessageBox.warning(self, "실행 엔진", message)

    def attach_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "이미지 첨부", "",
            "Images (*.png *.jpg *.jpeg *.webp *.bmp);;All files (*)",
        )
        if not path:
            return
        try:
            stored = import_image(path)
            self.pending_attachments.append(stored)
            self.update_attachment_info()
        except Exception as exc:
            QMessageBox.warning(self, "이미지 첨부", str(exc))

    def capture_screen(self) -> None:
        if self.capture_overlay is not None:
            return
        self.capture_overlay = ScreenCaptureOverlay()
        self.capture_overlay.captured.connect(self.screen_captured)
        self.capture_overlay.cancelled.connect(self.capture_cancelled)
        self.capture_overlay.destroyed.connect(lambda: setattr(self, "capture_overlay", None))
        self.capture_overlay.show()
        self.capture_overlay.raise_()
        self.capture_overlay.activateWindow()

    def screen_captured(self, path: str) -> None:
        self.pending_attachments.append(Path(path))
        self.update_attachment_info()
        self.status.setText("화면 캡처가 앱 내부 첨부 폴더에 저장됐습니다.")

    def capture_cancelled(self) -> None:
        self.status.setText("화면 캡처가 취소됐습니다.")

    def clear_pending_attachments(self) -> None:
        for path in self.pending_attachments:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        self.pending_attachments.clear()
        self.update_attachment_info()

    def update_attachment_info(self) -> None:
        names = [path.name for path in self.pending_attachments]
        if not names:
            self.attachment_info.setText("이미지 없음")
        elif len(names) == 1:
            self.attachment_info.setText(f"📎 {names[0]}")
        else:
            self.attachment_info.setText(f"📎 이미지 {len(names)}개 첨부됨")

    def projector_changed(self) -> None:
        selected = self.projector_box.currentData() or ""
        if self.engine.is_running() and getattr(self.engine, "projector_path", None):
            current = self.engine.projector_path.name
            if current != selected:
                self.engine.stop()
                self.status.setText("○ 비전 인코더 변경 · 다시 실행 필요")

    def delete_projector(self) -> None:
        name = self.projector_box.currentData() or ""
        if not name:
            QMessageBox.information(self, "비전 인코더", "삭제할 인코더를 선택하세요.")
            return
        answer = QMessageBox.question(
            self, "비전 인코더 삭제", f"앱 내부의 {name} 파일을 삭제할까요?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if self.engine.projector_path and self.engine.projector_path.name == name:
            self.engine.stop()
        try:
            (MODEL_DIR / name).unlink()
            self.refresh_models()
        except OSError as exc:
            QMessageBox.warning(self, "비전 인코더 삭제", str(exc))

    def load_chat_messages(self, chat_id: int) -> list[dict]:
        loaded = []
        rows = self.db.execute(
            "SELECT id,role,content FROM messages WHERE chat_id=? ORDER BY id", (chat_id,)
        ).fetchall()
        for row in rows:
            attachments = self.db.execute(
                "SELECT file_path FROM message_attachments WHERE message_id=? ORDER BY id",
                (row["id"],),
            ).fetchall()
            images = []
            for attachment in attachments:
                path = Path(attachment["file_path"]).resolve()
                try:
                    path.relative_to((DATA / "attachments").resolve())
                    if path.is_file():
                        images.append(str(path))
                except (ValueError, OSError):
                    continue
            loaded.append({"role": row["role"], "content": row["content"], "images": images})
        return loaded

    def clear_messages(self) -> None:
        while self.messages.count():
            item = self.messages.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.messages.addStretch(1)

    def show_welcome(self) -> None:
        self.clear_messages()
        label = QLabel("무엇을 도와드릴까요?\n\n모델 관리에서 GGUF 모델을 준비한 뒤 실행하세요.")
        label.setObjectName("Muted")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.messages.insertWidget(0, label, 1)

    def bubble(self, role: str, text: str, attachments: list[str] | None = None) -> QLabel:
        frame = QFrame()
        frame.setObjectName("BubbleUser" if role == "user" else "BubbleAssistant")
        frame.setMaximumWidth(760)
        frame_layout = QVBoxLayout(frame)
        label = QLabel(text)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        frame_layout.addWidget(label)
        for name in attachments or []:
            attachment_label = QLabel(f"📎 {name}")
            attachment_label.setObjectName("Muted")
            frame_layout.addWidget(attachment_label)
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        if role == "user":
            row_layout.addStretch(1)
            row_layout.addWidget(frame)
        else:
            row_layout.addWidget(frame)
            row_layout.addStretch(1)
        self.messages.insertWidget(max(0, self.messages.count() - 1), row)
        return label

    def refresh_chats(self) -> None:
        self.history.clear()
        for chat in self.db.execute("SELECT id,title FROM chats ORDER BY updated DESC LIMIT 100").fetchall():
            item = QListWidgetItem(chat["title"])
            item.setData(Qt.ItemDataRole.UserRole, chat["id"])
            self.history.addItem(item)

    def new_chat(self) -> None:
        self.stop_chat()
        now = time.time()
        cursor = self.db.execute(
            "INSERT INTO chats(title,model,created,updated) VALUES(?,?,?,?)",
            ("새 대화", self.model, now, now),
        )
        self.db.commit()
        self.chat_id = cursor.lastrowid
        self.chat_title.setText("새 대화")
        self.show_welcome()
        self.refresh_chats()
        self.navigate("chat")

    def open_chat(self, item: QListWidgetItem) -> None:
        self.stop_chat()
        self.chat_id = item.data(Qt.ItemDataRole.UserRole)
        chat = self.db.execute("SELECT * FROM chats WHERE id=?", (self.chat_id,)).fetchone()
        if not chat:
            return
        self.chat_title.setText(chat["title"])
        if chat["model"]:
            self.model_box.setCurrentText(chat["model"])
        self.clear_messages()
        rows = self.db.execute(
            "SELECT id,role,content FROM messages WHERE chat_id=? ORDER BY id", (self.chat_id,)
        ).fetchall()
        for message in rows:
            names = [
                Path(item["file_path"]).name
                for item in self.db.execute(
                    "SELECT file_path FROM message_attachments WHERE message_id=? ORDER BY id",
                    (message["id"],),
                ).fetchall()
            ]
            self.bubble(message["role"], message["content"], names)
        self.navigate("chat")

    def delete_chat(self) -> None:
        if not self.chat_id:
            return
        answer = QMessageBox.question(
            self, "대화 삭제", "현재 대화와 메시지를 삭제할까요?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        attachment_rows = self.db.execute(
            "SELECT ma.file_path FROM message_attachments ma JOIN messages m ON m.id=ma.message_id WHERE m.chat_id=?",
            (self.chat_id,),
        ).fetchall()
        self.db.execute("DELETE FROM chats WHERE id=?", (self.chat_id,))
        self.db.commit()
        for row in attachment_rows:
            try:
                Path(row["file_path"]).unlink(missing_ok=True)
            except OSError:
                pass
        self.chat_id = None
        self.show_welcome()
        self.refresh_chats()

    def send_message(self) -> None:
        text = self.input.toPlainText().strip()
        if not text and not self.pending_attachments:
            return
        if not text and self.pending_attachments:
            text = "첨부한 이미지를 분석하고 설명해 줘."
        if self.worker and self.worker.isRunning():
            self.stop_chat()
            return
        if self.pending_attachments and len(self.pending_attachments) > 4:
            QMessageBox.warning(self, "이미지 첨부", "한 번에 최대 4장의 이미지만 첨부할 수 있습니다.")
            return
        if self.pending_attachments:
            selected_projector = self.projector_box.currentData() or ""
            active_projector = self.engine.projector_path.name if self.engine.projector_path else ""
            if not selected_projector or not self.engine.is_running() or selected_projector != active_projector:
                QMessageBox.warning(
                    self, "비전 모델이 필요합니다",
                    "비전 모델과 해당 mmproj 인코더를 선택한 뒤 [선택 모델 실행]을 눌러 다시 실행하세요.",
                )
                return
        if not self.engine.is_running():
            QMessageBox.warning(self, "로컬 AI", "모델 관리에서 선택한 모델을 먼저 실행하세요.")
            return
        if not self.model:
            QMessageBox.warning(self, "로컬 AI", "설치된 모델을 선택하세요.")
            return
        if not self.chat_id:
            self.new_chat()
        now = time.time()
        self.db.execute(
            "INSERT INTO messages(chat_id,role,content,created) VALUES(?,?,?,?)",
            (self.chat_id, "user", text, now),
        )
        message_id = self.db.execute("SELECT last_insert_rowid()").fetchone()[0]
        for attachment_path in self.pending_attachments:
            self.db.execute(
                "INSERT INTO message_attachments(message_id,file_path) VALUES(?,?)",
                (message_id, str(attachment_path.resolve())),
            )
        attachment_names = [path.name for path in self.pending_attachments]
        self.pending_attachments.clear()
        self.update_attachment_info()
        self.db.execute("UPDATE chats SET updated=?,model=? WHERE id=?", (now, self.model, self.chat_id))
        self.db.commit()
        if self.chat_title.text() == "새 대화":
            title = text[:36] + ("…" if len(text) > 36 else "")
            self.db.execute("UPDATE chats SET title=? WHERE id=?", (title, self.chat_id))
            self.db.commit()
            self.chat_title.setText(title)
        self.bubble("user", text, attachment_names)
        self.input.clear()
        self.answer = ""
        self.answer_label = self.bubble("assistant", "에이전트 작업 준비 중…" if self.agent_mode.isChecked() else "생성 중…")
        messages = self.load_chat_messages(self.chat_id)
        self.send.setText("■")
        if self.agent_mode.isChecked():
            self.worker = AgentWorker(messages)
            self.worker.activity.connect(self.agent_activity)
            self.worker.approval_requested.connect(self.agent_approval)
            self.worker.completed.connect(self.agent_done)
            self.worker.failed.connect(self.chat_error)
        else:
            self.worker = ChatWorker(messages)
            self.worker.token.connect(self.add_token)
            self.worker.completed.connect(self.chat_done)
            self.worker.failed.connect(self.chat_error)
        self.worker.start()

    def agent_activity(self, message: str) -> None:
        self.status.setText(message)

    def agent_approval(self, request: ApprovalRequest) -> None:
        dialog = QMessageBox(self)
        dialog.setWindowTitle("에이전트 작업 승인")
        dialog.setIcon(QMessageBox.Icon.Question)
        dialog.setText("에이전트가 파일 또는 로컬 메모리 변경을 요청했습니다.")
        dialog.setInformativeText(
            "아래 상세 내용을 확인하세요. 허용을 누르면 앱 내부 작업공간 또는 로컬 메모리만 변경됩니다."
        )
        dialog.setDetailedText(request.summary)
        dialog.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        dialog.setDefaultButton(QMessageBox.StandardButton.No)
        answer = dialog.exec()
        request.decide(answer == QMessageBox.StandardButton.Yes)

    def agent_done(self, answer: str) -> None:
        self.answer = answer
        self.answer_label.setText(answer)
        if answer:
            self.db.execute(
                "INSERT INTO messages(chat_id,role,content,created) VALUES(?,?,?,?)",
                (self.chat_id, "assistant", answer, time.time()),
            )
            self.db.commit()
        self.send.setText("↑")
        self.worker = None
        self.status.setText("에이전트 작업 완료")
        self.refresh_chats()

    def add_token(self, token: str) -> None:
        self.answer += token
        self.answer_label.setText(self.answer)

    def chat_done(self, stats: dict) -> None:
        if self.answer:
            self.db.execute(
                "INSERT INTO messages(chat_id,role,content,created) VALUES(?,?,?,?)",
                (self.chat_id, "assistant", self.answer, time.time()),
            )
            self.db.commit()
        if not self.answer:
            self.answer_label.setText("응답이 취소되었거나 비어 있습니다.")
        self.send.setText("↑")
        self.worker = None
        self.refresh_chats()
        parts = []
        if stats.get("ttft_s") is not None:
            parts.append(f"첫 토큰 {stats['ttft_s']}초")
        if stats.get("tokens_per_second") is not None:
            parts.append(f"{stats['tokens_per_second']} token/s")
        self.status.setText(" · ".join(parts) if parts else f"● {self.engine.backend.upper()} 엔진")

    def chat_error(self, message: str) -> None:
        self.answer_label.setText(self.answer + "\n\n오류: " + message)
        self.send.setText("↑")
        self.worker = None

    def stop_chat(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.send.setText("중지 중…")

    def eventFilter(self, obj, event):
        from PySide6.QtCore import QEvent
        if (
            obj is self.input
            and event.type() == QEvent.Type.KeyPress
            and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        ):
            self.send_message()
            return True
        return super().eventFilter(obj, event)

    def reset_data(self) -> None:
        answer = QMessageBox.question(
            self, "앱 데이터 초기화",
            "대화, 설정, 다운로드 모델, 첨부파일, 캐시와 로그를 모두 삭제합니다. 계속할까요?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        phrase, ok = QInputDialog.getText(self, "최종 확인", "계속하려면 DELETE 입력:")
        if not ok or phrase != "DELETE":
            return
        self.stop_chat()
        if self.worker and self.worker.isRunning():
            self.worker.wait(3000)
        if self.capture_overlay is not None:
            self.capture_overlay.close()
        if self.catalog_worker and self.catalog_worker.isRunning():
            self.catalog_worker.wait(1000)
        if self.engine_worker and self.engine_worker.isRunning():
            self.engine_worker.wait(1000)
        self.engine.stop()
        self.db.close()
        try:
            shutil.rmtree(DATA)
            prepare_storage()
            self.db = connect_db()
            self.chat_id = None
            self.model = ""
            self.pending_attachments.clear()
            self.update_attachment_info()
            self.apply_theme()
            self.refresh_chats()
            self.refresh_models()
            self.show_welcome()
            self.engine_text.setText("앱 데이터가 초기화됐습니다.")
        except Exception as exc:
            QMessageBox.critical(self, "앱 데이터 초기화", str(exc))

    def closeEvent(self, event) -> None:
        self.stop_chat()
        if self.worker and self.worker.isRunning():
            self.worker.wait(2500)
        if self.download_worker and self.download_worker.isRunning():
            self.download_worker.cancel()
            self.download_worker.wait(3000)
        if self.catalog_worker and self.catalog_worker.isRunning():
            self.catalog_worker.wait(1000)
        if self.engine_worker and self.engine_worker.isRunning():
            self.engine_worker.wait(1000)
        if self.capture_overlay is not None:
            self.capture_overlay.close()
        self.engine.stop()
        self.db.close()
        super().closeEvent(event)


def main() -> int:
    try:
        prepare_storage()
    except Exception as exc:
        app = QApplication(sys.argv)
        QMessageBox.critical(None, "Local AI Studio", str(exc))
        return 2
    app = QApplication(sys.argv)
    database = connect_db()
    engine = LocalEngine()
    window = MainWindow(database, engine)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
