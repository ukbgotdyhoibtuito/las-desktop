from __future__ import annotations

import shutil
import sqlite3
import sys
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QStackedWidget,
    QVBoxLayout, QWidget,
)

from engine_runtime import (
    DATA, MODEL_DIR, ChatWorker, EngineStartWorker, HuggingFaceCatalogWorker,
    LocalEngine, ModelDownloadWorker, list_local_models, prepare_storage,
)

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
        self.setWindowTitle("Local AI Studio")
        self.resize(1080, 740)
        self.setMinimumSize(780, 520)
        self.theme = self.setting("theme", "dark")
        self.build()
        self.apply_theme()
        self.refresh_chats()
        self.refresh_models()
        self.show_welcome()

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
        row = QHBoxLayout(composer)
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("메시지를 입력하세요 · Enter 전송 / Shift+Enter 줄바꿈")
        self.input.setFixedHeight(74)
        self.input.installEventFilter(self)
        row.addWidget(self.input, 1)
        self.send = QPushButton("↑")
        self.send.setObjectName("Primary")
        self.send.setFixedSize(44, 42)
        self.send.clicked.connect(self.send_message)
        row.addWidget(self.send)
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
        self.download_button = QPushButton("선택 모델 다운로드")
        self.download_button.clicked.connect(self.download_model)
        file_row.addWidget(self.download_button)
        layout.addLayout(file_row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.progress_text = QLabel("다운로드는 선택한 모델에 대해서만 시작됩니다.")
        layout.addWidget(self.progress_text)

        layout.addWidget(QLabel("앱 폴더에 저장된 모델"))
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
        previous = self.model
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
        if not local_models:
            self.status.setText("○ 모델 미설치")
            self.engine_text.setText("Hugging Face에서 GGUF 모델을 다운로드하세요.")
        elif self.engine.is_running():
            self.status.setText(f"● {self.engine.backend.upper()} 엔진 실행 중")
        else:
            self.status.setText(f"○ 모델 {len(local_models)}개 준비됨")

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
                self.remote_files.addItem(item["name"] + suffix, item["name"])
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

    def connect_engine(self) -> None:
        if not self.model:
            QMessageBox.information(self, "실행 엔진", "먼저 GGUF 모델을 다운로드하고 선택하세요.")
            return
        if self.engine_worker and self.engine_worker.isRunning():
            return
        model_path = MODEL_DIR / self.model
        self.connect_button.setEnabled(False)
        self.engine_text.setText("GPU 사용 가능 여부와 모델을 확인하고 있습니다…")
        self.engine_worker = EngineStartWorker(self.engine, model_path)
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

    def bubble(self, role: str, text: str) -> QLabel:
        frame = QFrame()
        frame.setObjectName("BubbleUser" if role == "user" else "BubbleAssistant")
        frame.setMaximumWidth(760)
        frame_layout = QVBoxLayout(frame)
        label = QLabel(text)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        frame_layout.addWidget(label)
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
        for message in self.db.execute(
            "SELECT role,content FROM messages WHERE chat_id=? ORDER BY id", (self.chat_id,)
        ).fetchall():
            self.bubble(message["role"], message["content"])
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
        self.db.execute("DELETE FROM chats WHERE id=?", (self.chat_id,))
        self.db.commit()
        self.chat_id = None
        self.show_welcome()
        self.refresh_chats()

    def send_message(self) -> None:
        text = self.input.toPlainText().strip()
        if not text:
            return
        if self.worker and self.worker.isRunning():
            self.stop_chat()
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
        self.db.execute("UPDATE chats SET updated=?,model=? WHERE id=?", (now, self.model, self.chat_id))
        self.db.commit()
        if self.chat_title.text() == "새 대화":
            title = text[:36] + ("…" if len(text) > 36 else "")
            self.db.execute("UPDATE chats SET title=? WHERE id=?", (title, self.chat_id))
            self.db.commit()
            self.chat_title.setText(title)
        self.bubble("user", text)
        self.input.clear()
        self.answer = ""
        self.answer_label = self.bubble("assistant", "생성 중…")
        messages = [
            dict(message) for message in self.db.execute(
                "SELECT role,content FROM messages WHERE chat_id=? ORDER BY id", (self.chat_id,)
            ).fetchall()
        ]
        self.send.setText("■")
        self.worker = ChatWorker(messages)
        self.worker.token.connect(self.add_token)
        self.worker.completed.connect(self.chat_done)
        self.worker.failed.connect(self.chat_error)
        self.worker.start()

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
        self.engine.stop()
        self.db.close()
        try:
            shutil.rmtree(DATA)
            prepare_storage()
            self.db = connect_db()
            self.chat_id = None
            self.model = ""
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
