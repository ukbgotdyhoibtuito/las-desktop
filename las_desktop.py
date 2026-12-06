from __future__ import annotations

import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

APP_ROOT = Path(sys.argv[0]).resolve().parent
DATA = APP_ROOT / "data"
MODELS = DATA / "models" / "ollama"
DB_PATH = DATA / "studio.sqlite3"
HOST = "127.0.0.1"
PORT = 11435
BASE_URL = f"http://{HOST}:{PORT}"
OPENER = build_opener(ProxyHandler({}))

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

def prepare_storage():
    try:
        for p in (DATA, MODELS, DATA/"attachments", DATA/"outputs", DATA/"cache", DATA/"logs",
                  DATA/"tmp", DATA/"runtime_home"/"AppData"/"Roaming",
                  DATA/"runtime_home"/"AppData"/"Local"):
            p.mkdir(parents=True, exist_ok=True)
        probe = DATA/".write-check"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise RuntimeError(f"앱 폴더에 데이터를 저장할 수 없습니다. 쓰기 가능한 폴더로 앱 전체를 옮겨 주세요.\n{exc}") from exc

def connect_db():
    db = sqlite3.connect(DB_PATH, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA journal_mode=DELETE")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS chats(id INTEGER PRIMARY KEY, title TEXT NOT NULL, model TEXT NOT NULL DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE, role TEXT NOT NULL, content TEXT NOT NULL, created REAL NOT NULL);
    CREATE INDEX IF NOT EXISTS ix_messages_chat ON messages(chat_id,id);
    CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
    """)
    db.commit()
    return db

def local_request(path, payload=None, timeout=3):
    raw = json.dumps(payload).encode() if payload is not None else None
    req = Request(BASE_URL+path, data=raw, headers={"Content-Type":"application/json"})
    try:
        with OPENER.open(req, timeout=timeout) as response:
            return response.read()
    except HTTPError as exc:
        raise RuntimeError(exc.read().decode("utf-8","replace")[:1000]) from exc
    except (URLError, OSError, TimeoutError) as exc:
        raise RuntimeError(f"로컬 모델 엔진에 연결할 수 없습니다: {exc}") from exc

class Engine:
    def __init__(self):
        self.process = None
        self.lock = threading.RLock()

    def start(self):
        with self.lock:
            if self.running():
                return "로컬 엔진이 이미 실행 중입니다."
            exe = APP_ROOT/"runtime"/"ollama"/"ollama.exe"
            if not exe.is_file():
                raise RuntimeError("앱 전용 Ollama 실행 파일이 없습니다. runtime/ollama 폴더에 Windows용 Ollama 파일을 넣어 주세요. 시스템 전체 설치본은 자동 연결하지 않습니다.")
            env = os.environ.copy()
            env.update({
                "OLLAMA_HOST":f"{HOST}:{PORT}", "OLLAMA_MODELS":str(MODELS),
                "OLLAMA_NO_CLOUD":"1", "OLLAMA_NOHISTORY":"1", "OLLAMA_ORIGINS":"",
                "HOME":str(DATA/"runtime_home"), "USERPROFILE":str(DATA/"runtime_home"),
                "APPDATA":str(DATA/"runtime_home"/"AppData"/"Roaming"),
                "LOCALAPPDATA":str(DATA/"runtime_home"/"AppData"/"Local"),
                "TEMP":str(DATA/"tmp"), "TMP":str(DATA/"tmp"),
            })
            log = (DATA/"logs"/"ollama.log").open("ab")
            flags = getattr(subprocess,"CREATE_NO_WINDOW",0)
            self.process = subprocess.Popen([str(exe),"serve"], cwd=str(exe.parent), env=env,
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                creationflags=flags)
        for _ in range(30):
            if self.running():
                return "앱 전용 Ollama 엔진 연결됨"
            if self.process.poll() is not None:
                break
            time.sleep(.25)
        raise RuntimeError(f"로컬 엔진을 시작하지 못했습니다. 로그: {DATA/'logs'/'ollama.log'}")

    def running(self):
        try:
            with socket.create_connection((HOST,PORT),timeout=.4):
                return True
        except OSError:
            return False

    def stop(self):
        with self.lock:
            p,self.process=self.process,None
        if p and p.poll() is None:
            p.terminate()
            try:p.wait(timeout=3)
            except subprocess.TimeoutExpired:p.kill()

    def models(self):
        return json.loads(local_request("/api/tags")).get("models",[])

class ConnectWorker(QThread):
    result=Signal(bool,str,list)
    def __init__(self,engine):super().__init__();self.engine=engine
    def run(self):
        try:
            msg=self.engine.start();self.result.emit(True,msg,self.engine.models())
        except Exception as exc:self.result.emit(False,str(exc),[])

class ChatWorker(QThread):
    token=Signal(str); finished_result=Signal(dict); failed=Signal(str)
    def __init__(self,model,messages):super().__init__();self.model=model;self.messages=messages;self.cancel=threading.Event()
    def stop(self):self.cancel.set()
    def run(self):
        payload=json.dumps({"model":self.model,"messages":self.messages,"stream":True,
            "think":False,"keep_alive":"5m","options":{"temperature":0.7}}).encode()
        req=Request(BASE_URL+"/api/chat",data=payload,headers={"Content-Type":"application/json"})
        try:
            with OPENER.open(req,timeout=3600) as response:
                sock=getattr(getattr(getattr(response,"fp",None),"raw",None),"_sock",None)
                if sock:sock.settimeout(.5)
                first=None; start=time.perf_counter(); final={}
                while not self.cancel.is_set():
                    try:line=response.readline()
                    except (TimeoutError,socket.timeout):continue
                    if not line:break
                    item=json.loads(line.decode("utf-8"))
                    text=item.get("message",{}).get("content","")
                    if text:
                        if first is None:first=time.perf_counter()
                        self.token.emit(text)
                    if item.get("done"):final=item;break
                elapsed=max(time.perf_counter()-start,1e-6)
                count=int(final.get("eval_count") or 0); eval_s=(final.get("eval_duration") or 0)/1e9
                self.finished_result.emit({"cancelled":self.cancel.is_set(),"ttft_s":round(first-start,3) if first else None,
                    "tokens_per_second":round(count/eval_s,2) if eval_s>0 else None,
                    "load_duration_s":round((final.get("load_duration") or 0)/1e9,3)})
        except Exception as exc:self.failed.emit(str(exc))

class PullWorker(QThread):
    progress=Signal(dict); finished_result=Signal(bool,str)
    def __init__(self,name):super().__init__();self.name=name;self.cancel=threading.Event()
    def stop(self):self.cancel.set()
    def run(self):
        req=Request(BASE_URL+"/api/pull",data=json.dumps({"name":self.name,"stream":True}).encode(),headers={"Content-Type":"application/json"})
        try:
            with OPENER.open(req,timeout=3600) as response:
                while not self.cancel.is_set():
                    line=response.readline()
                    if not line:break
                    event=json.loads(line.decode("utf-8"));self.progress.emit(event)
                    if event.get("error"):raise RuntimeError(event["error"])
            if self.cancel.is_set():self.finished_result.emit(False,"다운로드를 중지했습니다.")
            else:self.finished_result.emit(True,"다운로드 완료")
        except Exception as exc:self.finished_result.emit(False,str(exc))

class MainWindow(QMainWindow):
    def __init__(self,db,engine):
        super().__init__();self.db=db;self.engine=engine;self.chat_id=None;self.model="";self.answer="";self.worker=None
        self.setWindowTitle("Local AI Studio");self.resize(1080,740);self.setMinimumSize(780,520)
        self.theme=self.setting("theme","dark");self.build();self.apply_theme();self.refresh_chats()
        self.show_welcome()

    def setting(self,key,default):
        row=self.db.execute("SELECT value FROM settings WHERE key=?",(key,)).fetchone()
        return row[0] if row else default

    def build(self):
        base=QWidget();self.setCentralWidget(base);root=QVBoxLayout(base);root.setContentsMargins(0,0,0,0);root.setSpacing(0)
        top=QFrame();top.setObjectName("Top");r=QHBoxLayout(top);r.setContentsMargins(14,8,14,8)
        menu=QPushButton("☰");menu.setFixedSize(38,36);menu.clicked.connect(self.drawer_open);r.addWidget(menu)
        brand=QLabel("✳  Local AI Studio");brand.setStyleSheet("font-weight:650;font-size:12pt");r.addWidget(brand);r.addStretch(1)
        self.model_box=QComboBox();self.model_box.setMinimumWidth(180);self.model_box.currentTextChanged.connect(self.set_model);r.addWidget(self.model_box)
        self.status=QLabel("○ 엔진 오프라인");self.status.setObjectName("Muted");r.addWidget(self.status);root.addWidget(top)
        self.stack=QStackedWidget();root.addWidget(self.stack,1)
        self.chat=self.chat_page();self.model_page=self.models_page();self.settings_page=self.settings_screen()
        self.stack.addWidget(self.chat);self.stack.addWidget(self.model_page);self.stack.addWidget(self.settings_page)
        self.scrim=QFrame(base);self.scrim.setStyleSheet("background:rgba(0,0,0,145)");self.scrim.hide();self.scrim.mousePressEvent=lambda e:self.drawer_close()
        self.drawer=QFrame(base);self.drawer.setObjectName("Drawer");self.drawer.setFixedWidth(270);self.drawer.hide()
        d=QVBoxLayout(self.drawer);d.setContentsMargins(14,14,14,14);d.setSpacing(7)
        row=QHBoxLayout();x=QLabel("✳");x.setStyleSheet("font-size:20pt;color:#6188ef");row.addWidget(x);t=QLabel("Local AI Studio");t.setStyleSheet("font-weight:650;font-size:12pt");row.addWidget(t);row.addStretch(1)
        close=QPushButton("×");close.clicked.connect(self.drawer_close);row.addWidget(close);d.addLayout(row)
        new=QPushButton("＋  새 대화");new.setObjectName("Primary");new.clicked.connect(lambda:(self.new_chat(),self.drawer_close()));d.addWidget(new)
        for key,label in [("chat","대화"),("models","모델 관리"),("settings","설정")]:
            b=QPushButton(label);b.setObjectName("Nav");b.clicked.connect(lambda checked=False,k=key:self.navigate(k));d.addWidget(b)
        d.addWidget(QLabel("최근 대화"));self.history=QListWidget();self.history.itemClicked.connect(self.open_chat);d.addWidget(self.history,1)

    def chat_page(self):
        page=QWidget();v=QVBoxLayout(page);v.setContentsMargins(26,18,26,16)
        head=QHBoxLayout();self.chat_title=QLabel("새 대화");self.chat_title.setObjectName("Title");head.addWidget(self.chat_title);head.addStretch(1)
        delete=QPushButton("대화 삭제");delete.clicked.connect(self.delete_chat);head.addWidget(delete);v.addLayout(head)
        self.scroll=QScrollArea();self.scroll.setWidgetResizable(True);self.message_root=QWidget();self.messages=QVBoxLayout(self.message_root);self.messages.addStretch(1);self.scroll.setWidget(self.message_root);v.addWidget(self.scroll,1)
        bar=QFrame();bar.setObjectName("Composer");r=QHBoxLayout(bar);self.input=QPlainTextEdit();self.input.setPlaceholderText("메시지를 입력하세요 · Enter 전송 / Shift+Enter 줄바꿈");self.input.setFixedHeight(74);self.input.installEventFilter(self);r.addWidget(self.input,1)
        self.send=QPushButton("↑");self.send.setObjectName("Primary");self.send.setFixedSize(44,42);self.send.clicked.connect(self.send_message);r.addWidget(self.send);v.addWidget(bar)
        return page

    def models_page(self):
        p=QWidget();v=QVBoxLayout(p);v.setContentsMargins(28,22,28,22)
        h=QLabel("모델 관리");h.setObjectName("Title");v.addWidget(h);v.addWidget(QLabel("앱 전용 Ollama 엔진과 모델을 관리합니다."))
        row=QHBoxLayout();self.engine_text=QLabel("엔진 연결 전");row.addWidget(self.engine_text,1)
        self.connect_button=QPushButton("로컬 엔진 시작");self.connect_button.setObjectName("Primary");self.connect_button.clicked.connect(self.connect_engine);row.addWidget(self.connect_button);v.addLayout(row)
        row=QHBoxLayout();self.model_name=QLineEdit();self.model_name.setPlaceholderText("예: qwen3:4b");row.addWidget(self.model_name,1)
        pull=QPushButton("모델 다운로드");pull.clicked.connect(self.pull_model);row.addWidget(pull);v.addLayout(row)
        self.progress=QProgressBar();self.progress.setValue(0);v.addWidget(self.progress);self.pull_text=QLabel("다운로드는 직접 요청한 경우에만 시작됩니다.");v.addWidget(self.pull_text)
        self.model_list=QListWidget();v.addWidget(self.model_list,1)
        row=QHBoxLayout()
        for label,fn in [("선택 모델 사용",self.use_model),("선택 모델 삭제",self.delete_model),("새로고침",self.refresh_models)]:
            b=QPushButton(label);b.clicked.connect(fn);row.addWidget(b)
        v.addLayout(row);return p

    def settings_screen(self):
        p=QWidget();v=QVBoxLayout(p);v.setContentsMargins(28,22,28,22);h=QLabel("설정");h.setObjectName("Title");v.addWidget(h)
        row=QHBoxLayout();row.addWidget(QLabel("화면 테마"));self.theme_box=QComboBox();self.theme_box.addItem("다크","dark");self.theme_box.addItem("라이트","light");self.theme_box.setCurrentIndex(0 if self.theme=="dark" else 1);self.theme_box.currentIndexChanged.connect(self.change_theme);row.addWidget(self.theme_box);v.addLayout(row)
        v.addWidget(QLabel(f"모든 앱 데이터 저장 위치: {DATA}"))
        reset=QPushButton("앱 데이터 전체 삭제");reset.clicked.connect(self.reset_data);v.addWidget(reset);v.addStretch(1);return p

    def resizeEvent(self,e):
        super().resizeEvent(e)
        if self.scrim.isVisible():self.scrim.setGeometry(self.centralWidget().rect())
        if self.drawer.isVisible():self.drawer.setGeometry(0,0,self.drawer.width(),self.centralWidget().height())
    def drawer_open(self):
        self.scrim.setGeometry(self.centralWidget().rect());self.scrim.show();self.drawer.setGeometry(0,0,self.drawer.width(),self.centralWidget().height());self.drawer.show();self.scrim.raise_();self.drawer.raise_()
    def drawer_close(self):self.drawer.hide();self.scrim.hide()
    def navigate(self,key):
        self.stack.setCurrentWidget({"chat":self.chat,"models":self.model_page,"settings":self.settings_page}[key]);self.drawer_close()
        if key=="models":self.refresh_models()
    def apply_theme(self):QApplication.instance().setStyleSheet(DARK if self.theme=="dark" else LIGHT)
    def change_theme(self):
        self.theme=self.theme_box.currentData();self.db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)",("theme",self.theme));self.db.commit();self.apply_theme()
    def set_model(self,name):
        self.model=name
        if self.chat_id:self.db.execute("UPDATE chats SET model=?,updated=? WHERE id=?",(name,time.time(),self.chat_id));self.db.commit()
    def refresh_models(self):
        try:
            models=self.engine.models();names=[]
            self.model_list.clear()
            for m in models:
                name=m.get("name") or m.get("model")
                if name:names.append(name);item=QListWidgetItem(name);item.setData(Qt.ItemDataRole.UserRole,name);self.model_list.addItem(item)
            old=self.model;self.model_box.clear();self.model_box.addItems(names)
            if old in names:self.model_box.setCurrentText(old)
            self.status.setText("● 엔진 연결됨")
        except Exception as exc:self.engine_text.setText(str(exc))
    def connect_engine(self):
        self.connect_button.setEnabled(False);self.connect_worker=ConnectWorker(self.engine);self.connect_worker.result.connect(self.connected);self.connect_worker.start()
    def connected(self,ok,msg,models):
        self.connect_button.setEnabled(True);self.engine_text.setText(msg)
        if ok:
            self.status.setText("● 엔진 연결됨");self.model_list.clear();names=[]
            for m in models:
                n=m.get("name") or m.get("model")
                if n:names.append(n);it=QListWidgetItem(n);it.setData(Qt.ItemDataRole.UserRole,n);self.model_list.addItem(it)
            old=self.model;self.model_box.clear();self.model_box.addItems(names)
            if old in names:self.model_box.setCurrentText(old)
        else:QMessageBox.warning(self,"로컬 엔진",msg)
    def pull_model(self):
        name=self.model_name.text().strip()
        if not name:return QMessageBox.information(self,"모델","모델 이름을 입력하세요.")
        if not self.engine.running():return QMessageBox.warning(self,"모델","먼저 로컬 엔진을 시작하세요.")
        self.pull_worker=PullWorker(name);self.progress.setValue(0);self.pull_worker.progress.connect(self.pull_progress);self.pull_worker.finished_result.connect(self.pull_done);self.pull_worker.start()
    def pull_progress(self,e):
        self.pull_text.setText(e.get("status","다운로드 중"))
        if e.get("total"):self.progress.setValue(int(e.get("completed",0)*100/e["total"]))
    def pull_done(self,ok,msg):
        self.pull_text.setText(msg)
        if ok:self.model_name.clear();self.refresh_models()
        else:QMessageBox.warning(self,"다운로드",msg)
    def use_model(self):
        item=self.model_list.currentItem()
        if item:self.model_box.setCurrentText(item.data(Qt.ItemDataRole.UserRole));self.navigate("chat")
    def delete_model(self):
        item=self.model_list.currentItem()
        if not item:return
        name=item.data(Qt.ItemDataRole.UserRole)
        if QMessageBox.question(self,"모델 삭제",f"앱 내부 저장소의 {name} 모델을 삭제할까요?",QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        try:local_request("/api/delete",{"name":name},30);self.refresh_models()
        except Exception as exc:QMessageBox.warning(self,"모델 삭제",str(exc))
    def clear_messages(self):
        while self.messages.count():
            item=self.messages.takeAt(0)
            if item.widget():item.widget().deleteLater()
        self.messages.addStretch(1)
    def show_welcome(self):
        self.clear_messages();lab=QLabel("무엇을 도와드릴까요?\\n\\n로컬 모델을 연결하고 대화를 시작하세요.");lab.setObjectName("Muted");lab.setAlignment(Qt.AlignmentFlag.AlignCenter);self.messages.insertWidget(0,lab,1)
    def bubble(self,role,text):
        frame=QFrame();frame.setObjectName("BubbleUser" if role=="user" else "BubbleAssistant");frame.setMaximumWidth(760);lay=QVBoxLayout(frame);lab=QLabel(text);lab.setWordWrap(True);lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse);lay.addWidget(lab)
        row=QWidget();r=QHBoxLayout(row);r.setContentsMargins(0,0,0,0)
        if role=="user":r.addStretch(1);r.addWidget(frame)
        else:r.addWidget(frame);r.addStretch(1)
        self.messages.insertWidget(max(0,self.messages.count()-1),row);return lab
    def refresh_chats(self):
        self.history.clear()
        for c in self.db.execute("SELECT id,title FROM chats ORDER BY updated DESC LIMIT 100").fetchall():
            it=QListWidgetItem(c["title"]);it.setData(Qt.ItemDataRole.UserRole,c["id"]);self.history.addItem(it)
    def new_chat(self):
        self.stop_chat();now=time.time();cur=self.db.execute("INSERT INTO chats(title,model,created,updated) VALUES(?,?,?,?)",("새 대화",self.model,now,now));self.db.commit();self.chat_id=cur.lastrowid;self.chat_title.setText("새 대화");self.show_welcome();self.refresh_chats();self.navigate("chat")
    def open_chat(self,item):
        self.stop_chat();self.chat_id=item.data(Qt.ItemDataRole.UserRole);chat=self.db.execute("SELECT * FROM chats WHERE id=?",(self.chat_id,)).fetchone()
        if not chat:return
        self.chat_title.setText(chat["title"]);self.model_box.setCurrentText(chat["model"]);self.clear_messages()
        for m in self.db.execute("SELECT role,content FROM messages WHERE chat_id=? ORDER BY id",(self.chat_id,)).fetchall():self.bubble(m["role"],m["content"])
        self.navigate("chat")
    def delete_chat(self):
        if not self.chat_id:return
        if QMessageBox.question(self,"대화 삭제","현재 대화와 메시지를 삭제할까요?",QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        self.db.execute("DELETE FROM chats WHERE id=?",(self.chat_id,));self.db.commit();self.chat_id=None;self.show_welcome();self.refresh_chats()
    def send_message(self):
        text=self.input.toPlainText().strip()
        if not text:return
        if self.worker and self.worker.isRunning():self.stop_chat();return
        if not self.engine.running():return QMessageBox.warning(self,"로컬 AI","모델 관리에서 엔진을 먼저 시작하세요.")
        if not self.model:return QMessageBox.warning(self,"로컬 AI","설치된 모델을 선택하세요.")
        if not self.chat_id:self.new_chat()
        now=time.time();self.db.execute("INSERT INTO messages(chat_id,role,content,created) VALUES(?,?,?,?)",(self.chat_id,"user",text,now));self.db.execute("UPDATE chats SET updated=?,model=? WHERE id=?",(now,self.model,self.chat_id));self.db.commit()
        self.bubble("user",text);self.input.clear();self.answer="";self.answer_label=self.bubble("assistant","생성 중…")
        messages=[dict(m) for m in self.db.execute("SELECT role,content FROM messages WHERE chat_id=? ORDER BY id",(self.chat_id,)).fetchall()]
        self.send.setText("■");self.worker=ChatWorker(self.model,messages);self.worker.token.connect(self.add_token);self.worker.finished_result.connect(self.chat_done);self.worker.failed.connect(self.chat_error);self.worker.start()
    def add_token(self,t):self.answer+=t;self.answer_label.setText(self.answer)
    def chat_done(self,stats):
        if self.answer:self.db.execute("INSERT INTO messages(chat_id,role,content,created) VALUES(?,?,?,?)",(self.chat_id,"assistant",self.answer,time.time()));self.db.commit()
        if not self.answer:self.answer_label.setText("응답이 취소되었거나 비어 있습니다.")
        self.send.setText("↑");self.worker=None;self.refresh_chats()
        bits=[]
        if stats.get("ttft_s") is not None:bits.append(f"첫 토큰 {stats['ttft_s']}초")
        if stats.get("tokens_per_second") is not None:bits.append(f"{stats['tokens_per_second']} token/s")
        self.status.setText(" · ".join(bits) or "완료")
    def chat_error(self,msg):self.answer_label.setText(self.answer+"\\n\\n오류: "+msg);self.send.setText("↑");self.worker=None
    def stop_chat(self):
        if self.worker and self.worker.isRunning():self.worker.stop();self.send.setText("중지 중…")
    def eventFilter(self,obj,event):
        from PySide6.QtCore import QEvent
        if obj is self.input and event.type()==QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter) and not (event.modifiers()&Qt.KeyboardModifier.ShiftModifier):self.send_message();return True
        return super().eventFilter(obj,event)
    def reset_data(self):
        if QMessageBox.question(self,"앱 데이터 초기화","앱 내부의 대화, 설정, 모델, 첨부파일을 모두 삭제합니다. 계속할까요?",QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        phrase,ok=QInputDialog.getText(self,"최종 확인","계속하려면 DELETE 입력:")
        if not ok or phrase!="DELETE":return
        self.engine.stop();self.db.close();shutil.rmtree(DATA,ignore_errors=False);prepare_storage();self.db=connect_db();self.chat_id=None;self.model="";self.model_box.clear();self.show_welcome();self.refresh_chats()
    def closeEvent(self,event):
        self.stop_chat();self.engine.stop();self.db.close();super().closeEvent(event)

def main():
    try:prepare_storage()
    except Exception as exc:
        app=QApplication(sys.argv);QMessageBox.critical(None,"Local AI Studio",str(exc));return 2
    app=QApplication(sys.argv);db=connect_db();engine=Engine();window=MainWindow(db,engine);window.show();return app.exec()

if __name__=="__main__":
    raise SystemExit(main())
