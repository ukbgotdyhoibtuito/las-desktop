"""웹 UI와 분리된 Python 백엔드. UI 프레임워크에 의존하지 않는 작업 API를 제공한다."""
from __future__ import annotations

import base64
import html
import json
import mimetypes
import os
import re
import sqlite3
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from markdown_it import MarkdownIt
from mdit_py_plugins.tasklists import tasklists_plugin
from pathlib import Path

import web_engine as engine
import web_imagegen as imagegen
from web_agent import AgentRunner, SKIP_DIRECTORIES, TEXT_EXTENSIONS, WORKSPACE

def _create_markdown_renderer():
    parser = MarkdownIt("gfm-like", {"html": False, "linkify": True, "breaks": True})
    tasklists_plugin(parser)
    def render_fence(tokens, idx, options, env):
        token=tokens[idx]
        language=(token.info or "").strip().split(maxsplit=1)[0].lower() if token.info else ""
        code=token.content.rstrip("\n")
        previewable=language in {"html","htm","svg"} or (not language and bool(re.match(r"\s*(<!doctype html|<html|<svg)",code,re.I)))
        preview='<button type="button" data-code-action="preview">미리보기</button>' if previewable else ""
        return ('<section class="md-code"><header class="md-code-head"><span>'+html.escape(language or "코드")+'</span><nav>'
                '<button type="button" data-code-action="copy">복사</button><button type="button" data-code-action="save">저장</button>'+preview+
                '</nav></header><pre><code>'+html.escape(code)+'</code></pre></section>')
    parser.renderer.rules["fence"]=render_fence
    return parser

MARKDOWN = _create_markdown_renderer()


class DesktopAPI:
    def __init__(self):
        engine.prepare_storage()
        self.engine = engine.LocalEngine()
        self._db_lock = threading.RLock()
        self.db = sqlite3.connect(engine.DATA / "studio.sqlite3", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.discard_secret()  # 이전 실행에서 남은 시크릿 첨부 정리
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.executescript("""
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
        self.db.commit()
        self._lock = threading.RLock()
        self._jobs = {}
        self._settings_path = engine.DATA / "settings.json"
        self.settings = self._load_settings()

    def _load_settings(self):
        defaults = {"ctx": 8192, "max_tokens": 2048, "temperature": 0.7, "theme": "dark"}
        try:
            saved = json.loads(self._settings_path.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                defaults.update({k: saved[k] for k in defaults if k in saved})
        except (OSError, ValueError):
            pass
        try:
            rows = self.db.execute("SELECT key,value FROM settings").fetchall()
            stored = {row["key"]: row["value"] for row in rows}
            if "theme" in stored:
                defaults["theme"] = stored["theme"]
            for key, cast in (("ctx", int), ("max_tokens", int), ("temperature", float)):
                raw = stored.get("tune_" + key)
                if raw is not None:
                    defaults[key] = cast(raw)
        except (sqlite3.Error, TypeError, ValueError):
            pass
        engine.TUNING.update({k: defaults[k] for k in ("ctx", "max_tokens", "temperature")})
        return defaults

    def _save_settings(self):
        engine.DATA.mkdir(parents=True, exist_ok=True)
        temp = self._settings_path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, self._settings_path)
        with self._db_lock:
            self.db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", ("theme", self.settings["theme"]))
            for key in ("ctx", "max_tokens", "temperature"):
                self.db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", ("tune_" + key, str(self.settings[key])))
            self.db.commit()

    def render_markdown(self, content):
        return MARKDOWN.render(str(content or ""))

    def list_chats(self, query=""):
        query = str(query or "").strip()
        with self._db_lock:
            if query:
                rows = self.db.execute(
                    "SELECT id,title,updated FROM chats WHERE title LIKE ? ORDER BY updated DESC LIMIT 100",
                    ("%" + query + "%",),
                ).fetchall()
            else:
                rows = self.db.execute(
                    "SELECT id,title,updated FROM chats ORDER BY updated DESC LIMIT 100"
                ).fetchall()
        return {"items": [dict(row) for row in rows]}

    def create_chat(self, title="새 채팅"):
        now = time.time()
        title = (str(title or "새 채팅").strip()[:80] or "새 채팅")
        with self._db_lock:
            cur = self.db.execute(
                "INSERT INTO chats(title,model,created,updated) VALUES(?,?,?,?)",
                (title, self.engine.model_path.name if self.engine.model_path else "", now, now),
            )
            self.db.commit()
            return {"chat_id": cur.lastrowid}

    def save_message(self, chat_id, role, content, images=None):
        if role not in ("user", "assistant", "system"):
            return {"error": "메시지 역할이 올바르지 않습니다."}
        try:
            chat_id = int(chat_id)
        except (TypeError, ValueError):
            return {"error": "대화를 찾을 수 없습니다."}
        now = time.time()
        with self._db_lock:
            cur = self.db.execute(
                "INSERT INTO messages(chat_id,role,content,created) VALUES(?,?,?,?)",
                (chat_id, role, str(content or ""), now),
            )
            message_id = cur.lastrowid
            for raw_path in images or []:
                path = Path(str(raw_path)).resolve()
                if path.parent == (engine.DATA / "attachments").resolve() and path.is_file():
                    self.db.execute(
                        "INSERT INTO message_attachments(message_id,file_path) VALUES(?,?)",
                        (message_id, str(path)),
                    )
            self.db.execute("UPDATE chats SET updated=? WHERE id=?", (now, chat_id))
            self.db.commit()
        return {"ok": True}

    def load_chat(self, chat_id):
        try:
            chat_id = int(chat_id)
        except (TypeError, ValueError):
            return {"error": "대화를 찾을 수 없습니다."}
        with self._db_lock:
            chat = self.db.execute("SELECT id,title FROM chats WHERE id=?", (chat_id,)).fetchone()
            if not chat:
                return {"error": "대화를 찾을 수 없습니다."}
            rows = self.db.execute(
                "SELECT id,role,content FROM messages WHERE chat_id=? ORDER BY id", (chat_id,)
            ).fetchall()
            items = []
            for row in rows:
                attachments = self.db.execute(
                    "SELECT file_path FROM message_attachments WHERE message_id=?", (row["id"],)
                ).fetchall()
                images = []
                for item in attachments:
                    path = Path(item["file_path"]).resolve()
                    if path.parent == (engine.DATA / "attachments").resolve() and path.is_file():
                        images.append(str(path))
                items.append({"role": row["role"], "content": row["content"], "images": images})
        return {"chat": dict(chat), "messages": items}

    def rename_chat(self, chat_id, title):
        title = str(title or "").strip()[:100]
        if not title:
            return {"error": "채팅 이름을 입력하세요."}
        with self._db_lock:
            cur = self.db.execute("UPDATE chats SET title=?,updated=? WHERE id=?", (title, time.time(), int(chat_id)))
            self.db.commit()
        return {"ok": bool(cur.rowcount)}

    def delete_chat(self, chat_id):
        with self._db_lock:
            self.db.execute("DELETE FROM chats WHERE id=?", (int(chat_id),))
            self.db.commit()
        return {"ok": True}

    def get_state(self):
        hardware = engine.detect_hardware()
        return {
            "hardware": hardware,
            "model_budget_gb": engine.model_budget_gb(hardware),
            "models": [{"name": p.name, "path": str(p), "size": p.stat().st_size}
                       for p in engine.list_local_models()],
            "projectors": [{"name": p.name, "path": str(p)} for p in engine.list_local_projectors()],
            "image_models": [{"name": p.name, "path": str(p), "size": p.stat().st_size}
                             for p in imagegen.list_image_models()],
            "engine_running": self.engine.is_running(),
            "active_model": self.engine.model_path.name if self.engine.model_path else "",
            "backend": self.engine.backend,
            "settings": dict(self.settings),
        }

    def _new_job(self, kind):
        job_id = uuid.uuid4().hex
        job = {"id": job_id, "kind": kind, "events": [], "done": False,
               "cancel": threading.Event(), "lock": threading.Lock(), "result": None}
        with self._lock:
            self._jobs[job_id] = job
        return job

    def _emit(self, job, event, **data):
        with job["lock"]:
            job["events"].append({"event": event, **data})

    def _finish(self, job, result=None, error=None):
        job["result"] = result
        job["error"] = error
        job["done"] = True
        self._emit(job, "done", result=result, error=error)

    def poll_job(self, job_id):
        with self._lock:
            job = self._jobs.get(str(job_id))
        if not job:
            return {"events": [], "done": True, "error": "작업을 찾을 수 없습니다."}
        with job["lock"]:
            events, job["events"] = job["events"], []
            done, result, error = job["done"], job["result"], job.get("error")
        if done:
            with self._lock:
                self._jobs.pop(str(job_id), None)
        return {"events": events, "done": done, "result": result, "error": error}

    def cancel_job(self, job_id):
        with self._lock:
            job = self._jobs.get(str(job_id))
        if not job:
            return False
        job["cancel"].set()
        pending = job.get("approval")
        if pending is not None:
            pending.decide(False)
        response = job.get("response")
        if response is not None:
            try:
                response.close()
            except Exception:
                pass
        return True

    def start_model(self, model_path, projector_path=""):
        model = Path(str(model_path)).resolve()
        projector = Path(str(projector_path)).resolve() if projector_path else None
        if model.parent != engine.MODEL_DIR.resolve() or not model.is_file():
            return {"error": "앱 내부 모델 폴더의 모델을 선택해야 합니다."}
        if projector and (projector.parent != engine.MODEL_DIR.resolve() or not projector.is_file()
                          or "mmproj" not in projector.name.lower()):
            return {"error": "앱 내부의 mmproj 비전 인코더를 선택해야 합니다."}
        job = self._new_job("start")
        def work():
            try:
                self._emit(job, "status", message="모델을 불러오는 중…")
                message = self.engine.start(model, projector)
                self._finish(job, {"message": message})
            except Exception as exc:
                self._finish(job, error=str(exc))
        threading.Thread(target=work, daemon=True, name="model-start").start()
        return {"job_id": job["id"]}

    def stop_model(self):
        self.engine.stop()
        return {"ok": True}

    def delete_model(self, raw_path, image=False):
        path = Path(str(raw_path)).resolve()
        allowed_dir = imagegen.IMAGE_MODEL_DIR.resolve() if image else engine.MODEL_DIR.resolve()
        if path.parent != allowed_dir or not path.is_file():
            return {"error": "앱 내부 모델 파일만 삭제할 수 있습니다."}
        if not image and self.engine.is_running():
            if path == self.engine.model_path or path == self.engine.projector_path:
                return {"error": "현재 실행 중인 모델입니다. 먼저 모델을 중지하세요."}
        if image and path.suffix.lower() not in imagegen.IMAGE_MODEL_SUFFIXES:
            return {"error": "이미지 모델 파일 형식이 아닙니다."}
        if not image and path.suffix.lower() != ".gguf":
            return {"error": "GGUF 모델 파일만 삭제할 수 있습니다."}
        path.unlink()
        return {"ok": True}

    def send_message(self, messages):
        if not self.engine.is_running():
            return {"error": "먼저 모델 관리에서 대화 모델을 실행하세요."}
        if not isinstance(messages, list) or not messages:
            return {"error": "대화 내용이 비어 있습니다."}
        job = self._new_job("chat")
        def work():
            response = None
            try:
                payload = {
                    "model": engine.API_MODEL,
                    "messages": engine.trim_messages(engine.build_api_messages(messages)),
                    "stream": True,
                    "temperature": float(self.settings["temperature"]),
                    "max_tokens": int(self.settings["max_tokens"]),
                }
                request = urllib.request.Request(
                    engine.API_BASE + "/v1/chat/completions",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                started = time.perf_counter()
                with engine.LOCAL_OPENER.open(request, timeout=3600) as response:
                    job["response"] = response
                    while not job["cancel"].is_set():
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
                            packet = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        choices = packet.get("choices") or []
                        if choices:
                            delta = choices[0].get("delta") or {}
                            token = delta.get("content", "")
                            if isinstance(token, str) and token:
                                self._emit(job, "token", text=token)
                self._finish(job, {"cancelled": job["cancel"].is_set(),
                                   "elapsed_s": round(time.perf_counter() - started, 2)})
            except urllib.error.HTTPError as exc:
                if job["cancel"].is_set():
                    self._finish(job, {"cancelled": True, "elapsed_s": round(time.perf_counter() - started, 2)})
                else:
                    detail = exc.read().decode("utf-8", "replace")[:1200]
                    self._finish(job, error=f"HTTP {exc.code}: {detail}")
            except Exception as exc:
                if job["cancel"].is_set():
                    self._finish(job, {"cancelled": True, "elapsed_s": round(time.perf_counter() - started, 2)})
                else:
                    self._finish(job, error=str(exc))
        threading.Thread(target=work, daemon=True, name="chat-stream").start()
        return {"job_id": job["id"]}

    def start_agent(self, messages):
        if not self.engine.is_running():
            return {"error": "먼저 모델 관리에서 대화 모델을 실행하세요."}
        if not isinstance(messages, list) or not messages:
            return {"error": "에이전트 요청이 비어 있습니다."}
        job = self._new_job("agent")
        def activity(message):
            self._emit(job, "activity", text=str(message))
        def tool_event(event):
            self._emit(job, "tool", data=event)
        def approval_requested(approval):
            job["approval"] = approval
            self._emit(job, "approval", summary=approval.summary, info=approval.info)
        def completed(message):
            self._finish(job, {"text": str(message)})
        def failed(message):
            self._finish(job, error=str(message))
        runner = AgentRunner(messages, activity, tool_event, approval_requested, completed, failed)
        job["runner"] = runner
        threading.Thread(target=runner.run, daemon=True, name="agent-runner").start()
        return {"job_id": job["id"]}

    def decide_approval(self, job_id, approved):
        with self._lock:
            job = self._jobs.get(str(job_id))
        if not job:
            return {"error": "승인 요청을 찾을 수 없습니다."}
        pending = job.get("approval")
        if pending is None:
            return {"error": "대기 중인 승인 요청이 없습니다."}
        pending.decide(bool(approved))
        job["approval"] = None
        return {"ok": True}

    def search_models(self, query):
        query = str(query or "").strip()
        if not query:
            return {"items": []}
        params = urllib.parse.urlencode({"search": query, "filter": "gguf",
                                         "sort": "downloads", "direction": "-1", "limit": "24"})
        req = urllib.request.Request("https://huggingface.co/api/models?" + params,
                                     headers={"User-Agent": "Local-AI-Studio-Desktop"})
        with urllib.request.urlopen(req, timeout=25) as response:
            rows = json.loads(response.read().decode("utf-8"))
        return {"items": [{"id": x.get("id", ""), "downloads": x.get("downloads", 0)}
                          for x in rows if x.get("id")]}

    def repo_files(self, repo_id, image=False):
        repo_id = str(repo_id or "").strip()
        if not engine.valid_repo_id(repo_id):
            return {"error": "저장소는 사용자/모델 형식으로 입력하세요."}
        url = "https://huggingface.co/api/models/" + urllib.parse.quote(repo_id, safe="/") + "?blobs=true"
        req = urllib.request.Request(url, headers={"User-Agent": "Local-AI-Studio-Desktop"})
        with urllib.request.urlopen(req, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
        items = []
        for item in payload.get("siblings", []):
            name = item.get("rfilename", "")
            allowed = (".gguf", ".safetensors", ".ckpt") if image else (".gguf",)
            if name.lower().endswith(allowed) and (image or not re.search(r"-\d{5}-of-\d{5}\.gguf$", name, re.I)):
                size = item.get("size") or (item.get("lfs") or {}).get("size") or 0
                items.append({"name": name, "size": size})
        return {"items": sorted(items, key=lambda x: x["name"].casefold())}

    def download_model(self, repo_id, filename, image=False):
        repo_id, filename = str(repo_id or "").strip(), str(filename or "").strip()
        allowed = (".gguf", ".safetensors", ".ckpt") if image else (".gguf",)
        if not engine.valid_repo_id(repo_id) or not filename.lower().endswith(allowed):
            return {"error": "저장소 또는 모델 파일 형식이 올바르지 않습니다."}
        if Path(filename).name != filename:
            return {"error": "파일 이름 형식이 올바르지 않습니다."}
        destination_dir = imagegen.IMAGE_MODEL_DIR if image else engine.MODEL_DIR
        job = self._new_job("download")
        def work():
            target = destination_dir / (re.sub(r"[^A-Za-z0-9_.-]+", "__", repo_id) + "__" + filename)
            partial = engine.TEMP_DIR / (target.name + ".part")
            try:
                destination_dir.mkdir(parents=True, exist_ok=True)
                engine.TEMP_DIR.mkdir(parents=True, exist_ok=True)
                url = "https://huggingface.co/" + urllib.parse.quote(repo_id, safe="/") + "/resolve/main/" + urllib.parse.quote(filename, safe="/") + "?download=true"
                req = urllib.request.Request(url, headers={"User-Agent": "Local-AI-Studio-Desktop"})
                with urllib.request.urlopen(req, timeout=60) as response, partial.open("wb") as output:
                    total = int(response.headers.get("Content-Length") or 0)
                    done = 0
                    while True:
                        if job["cancel"].is_set():
                            raise InterruptedError("다운로드를 취소했습니다.")
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        output.write(chunk)
                        done += len(chunk)
                        self._emit(job, "progress", percent=int(done * 100 / total) if total else -1,
                                   text=f"{done / 1024**3:.2f} GB")
                if total and done < total:
                    raise RuntimeError("다운로드가 끝나지 않았습니다.")
                if not partial.exists() or partial.stat().st_size == 0:
                    raise RuntimeError("다운로드 파일이 비어 있습니다.")
                os.replace(partial, target)
                self._finish(job, {"path": str(target), "name": target.name})
            except Exception as exc:
                partial.unlink(missing_ok=True)
                self._finish(job, error=str(exc))
        threading.Thread(target=work, daemon=True, name="model-download").start()
        return {"job_id": job["id"]}

    def discard_secret(self):
        """시크릿 채팅에서 첨부한 이미지를 지운다."""
        for path in (engine.DATA / "attachments").glob("secret-*"):
            path.unlink(missing_ok=True)
        return {"ok": True}

    def upload_file(self, data_url, name="file.bin", secret=False):
        match = re.fullmatch(r"data:([A-Za-z0-9.+/-]+)?;base64,([A-Za-z0-9+/=]+)", str(data_url or ""))
        if not match:
            return {"error": "파일 데이터 형식이 올바르지 않습니다."}
        try:
            raw = base64.b64decode(match.group(2), validate=True)
        except (ValueError, base64.binascii.Error):
            return {"error": "파일 데이터를 읽을 수 없습니다."}
        if not raw or len(raw) > 20 * 1024 * 1024:
            return {"error": "파일 크기는 1바이트 이상 20MB 이하만 지원합니다."}
        safe_name = Path(str(name)).name
        folder = engine.DATA / "attachments"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (("secret-" if secret else "") + uuid.uuid4().hex + Path(safe_name).suffix[:16])
        path.write_bytes(raw)
        return {"path": str(path), "name": safe_name, "mime": match.group(1) or "application/octet-stream"}

    def upload_image(self, data_url, name="image.png", secret=False):
        match = re.fullmatch(r"data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=]+)", str(data_url or ""))
        if not match:
            return {"error": "PNG, JPEG, WebP 이미지 파일만 첨부할 수 있습니다."}
        raw = base64.b64decode(match.group(2), validate=True)
        if len(raw) > 20 * 1024 * 1024:
            return {"error": "이미지 크기는 20MB 이하만 지원합니다."}
        folder = engine.DATA / "attachments"
        folder.mkdir(parents=True, exist_ok=True)
        suffix = {"png": ".png", "jpeg": ".jpg", "webp": ".webp"}[match.group(1)]
        path = folder / (("secret-" if secret else "") + uuid.uuid4().hex + suffix)
        path.write_bytes(raw)
        return {"path": str(path), "name": Path(str(name)).name}

    def generate_image(self, prompt, negative="", width=512, height=512, steps=None, cfg=None, seed=-1, model_path=""):
        model = Path(str(model_path)).resolve()
        if model.parent not in (imagegen.IMAGE_MODEL_DIR.resolve(),):
            return {"error": "앱 내부 이미지 모델 폴더의 모델을 선택해야 합니다."}
        job = self._new_job("image")
        def work():
            try:
                result = imagegen.generate_image(
                    prompt=str(prompt), negative=str(negative), width=width, height=height,
                    steps=steps, cfg=cfg, seed=seed, model_path=model,
                    on_progress=lambda current, total: self._emit(job, "progress", current=current, total=total),
                    cancel=job["cancel"],
                )
                self._finish(job, {"path": str(result), "name": result.name})
            except Exception as exc:
                self._finish(job, error=str(exc))
        threading.Thread(target=work, daemon=True, name="image-generation").start()
        return {"job_id": job["id"]}

    def _library_roots(self):
        return (engine.DATA / "outputs", engine.DATA / "attachments", WORKSPACE)

    def _library_path(self, raw_path):
        candidate = Path(str(raw_path or "")).resolve()
        for root in self._library_roots():
            root = root.resolve()
            if candidate != root and root not in candidate.parents:
                continue
            if candidate.is_file():
                return candidate
        raise ValueError("라이브러리 내부 파일만 열 수 있습니다.")

    def list_library(self):
        image_suffixes = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
        paths = []
        for folder in self._library_roots()[:2]:
            folder.mkdir(parents=True, exist_ok=True)
            paths.extend(p for p in folder.iterdir() if p.is_file() and not p.is_symlink())
        if WORKSPACE.is_dir():
            count = 0
            for current, dirs, names in os.walk(WORKSPACE):
                dirs[:] = [name for name in dirs if name not in SKIP_DIRECTORIES and not name.startswith(".")]
                for name in names:
                    path = Path(current) / name
                    if path.is_file() and not path.is_symlink():
                        paths.append(path)
                        count += 1
                        if count >= 500:
                            dirs[:] = []
                            break
        unique = {str(p.resolve()): p for p in paths}
        items = []
        for path in unique.values():
            try:
                suffix = path.suffix.lower()
                kind = "image" if suffix in image_suffixes else ("web" if suffix in {".html", ".htm"} else "doc")
                stat = path.stat()
                items.append({"name": path.name, "path": str(path.resolve()), "size": stat.st_size,
                              "modified": stat.st_mtime, "kind": kind})
            except OSError:
                continue
        items.sort(key=lambda item: item["modified"], reverse=True)
        return {"items": items[:500]}

    def preview_library_file(self, raw_path):
        path = self._library_path(raw_path)
        if path.suffix.lower() not in TEXT_EXTENSIONS:
            return {"text": "", "message": "이 파일 형식은 텍스트 미리보기를 지원하지 않습니다."}
        if path.stat().st_size > 256 * 1024:
            return {"text": "", "message": "파일이 커서 미리보기를 생략했습니다. (256KB 초과)"}
        try:
            return {"text": path.read_text(encoding="utf-8", errors="replace"), "message": ""}
        except OSError as exc:
            return {"text": "", "message": f"열 수 없습니다: {exc}"}

    def get_library_image(self, raw_path):
        path = self._library_path(raw_path)
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if not mime.startswith("image/") or path.stat().st_size > 25 * 1024 * 1024:
            return ""
        return "data:" + mime + ";base64," + base64.b64encode(path.read_bytes()).decode("ascii")

    def open_library_item(self, raw_path, folder=False):
        path = self._library_path(raw_path)
        target = path.parent if folder else path
        try:
            if os.name == "nt":
                os.startfile(str(target))
            else:
                import webbrowser
                webbrowser.open(target.as_uri())
            return {"ok": True}
        except Exception as exc:
            return {"error": f"파일을 열지 못했습니다: {exc}"}

    def import_project_folder(self, source_text):
        source = Path(str(source_text or "")).resolve()
        if not source.is_dir():
            return {"error": "가져올 프로젝트 폴더를 찾을 수 없습니다."}
        ignored = {".git", "node_modules", ".venv", "__pycache__", "dist", "build", ".next", ".cache"}
        files, total_bytes = [], 0
        for item in source.rglob("*"):
            relative = item.relative_to(source)
            if item.is_symlink() or any(part in ignored for part in relative.parts):
                continue
            if item.is_file():
                total_bytes += item.stat().st_size
                files.append((item, relative))
                if len(files) > 5000 or total_bytes > 512 * 1024 * 1024:
                    return {"error": "프로젝트가 너무 큽니다. 최대 5,000개 파일, 전체 512MB까지 가져올 수 있습니다."}
        safe_name = "".join(char if char.isalnum() or char in "._- " else "_" for char in source.name).strip().replace(" ", "_") or "project"
        WORKSPACE.mkdir(parents=True, exist_ok=True)
        destination = WORKSPACE / safe_name
        if destination.exists():
            destination = WORKSPACE / f"{safe_name}_{time.strftime('%Y%m%d_%H%M%S')}"
        try:
            destination.mkdir(parents=True, exist_ok=False)
            for original, relative in files:
                target = destination / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(original, target)
            return {"ok": True, "count": len(files), "name": destination.name}
        except Exception as exc:
            shutil.rmtree(destination, ignore_errors=True)
            return {"error": f"프로젝트를 가져오지 못했습니다: {exc}"}

    def run_benchmark(self):
        if not self.engine.is_running():
            return {"error": "모델을 먼저 실행해 주세요."}
        job = self._new_job("benchmark")
        def work():
            payload = {"model": engine.API_MODEL, "temperature": 0, "max_tokens": 96, "stream": False,
                       "messages": [{"role": "user", "content": "로컬 AI의 장점을 세 문장으로 설명해 줘."}]}
            request = urllib.request.Request(engine.API_BASE + "/v1/chat/completions",
                data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"})
            started = time.perf_counter()
            try:
                with engine.LOCAL_OPENER.open(request, timeout=300) as response:
                    result = json.loads(response.read().decode("utf-8"))
                elapsed = time.perf_counter() - started
                timings = result.get("timings") or {}
                tokens = (result.get("usage") or {}).get("completion_tokens") or 0
                speed = timings.get("predicted_per_second") or (tokens / elapsed if tokens and elapsed else None)
                self._finish(job, {"generation_tps": round(speed, 1) if speed else None,
                    "prompt_tps": round(timings["prompt_per_second"], 1) if timings.get("prompt_per_second") else None,
                    "elapsed_s": round(elapsed, 2), "tokens": tokens, "backend": self.engine.backend.upper()})
            except Exception as exc:
                self._finish(job, error=str(exc))
        threading.Thread(target=work, daemon=True, name="model-benchmark").start()
        return {"job_id": job["id"]}

    def reset_data(self):
        with self._lock:
            if any(not job.get("done") for job in self._jobs.values()):
                return {"error": "백그라운드 작업이 실행 중입니다. 작업을 마친 뒤 다시 초기화해 주세요."}
            self._jobs.clear()
        try:
            self.engine.stop()
            with self._db_lock:
                self.db.close()
                engine.DATA.mkdir(parents=True, exist_ok=True)
                for child in engine.DATA.iterdir():
                    if child.name == "webview":
                        continue
                    if child.is_dir() and not child.is_symlink():
                        shutil.rmtree(child)
                    else:
                        child.unlink()
                (engine.DATA / ".reset-webview-on-next-start").write_text("1", encoding="utf-8")
                engine.prepare_storage()
                self.db = sqlite3.connect(engine.DATA / "studio.sqlite3", check_same_thread=False)
                self.db.row_factory = sqlite3.Row
                self.db.execute("PRAGMA foreign_keys=ON")
                self.db.execute("PRAGMA journal_mode=DELETE")
                self.db.executescript("""
                    CREATE TABLE IF NOT EXISTS chats(id INTEGER PRIMARY KEY,title TEXT NOT NULL,model TEXT NOT NULL DEFAULT '',created REAL NOT NULL,updated REAL NOT NULL);
                    CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY,chat_id INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,role TEXT NOT NULL,content TEXT NOT NULL,created REAL NOT NULL);
                    CREATE INDEX IF NOT EXISTS ix_messages_chat ON messages(chat_id,id);
                    CREATE TABLE IF NOT EXISTS message_attachments(id INTEGER PRIMARY KEY,message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,file_path TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                """)
                self.db.commit()
                self._settings_path = engine.DATA / "settings.json"
                self.settings = self._load_settings()
            return {"ok": True}
        except Exception as exc:
            try:
                engine.prepare_storage()
                with self._db_lock:
                    self.db = sqlite3.connect(engine.DATA / "studio.sqlite3", check_same_thread=False)
                    self.db.row_factory = sqlite3.Row
                    self.db.execute("PRAGMA foreign_keys=ON")
                    self.db.executescript("""
                        CREATE TABLE IF NOT EXISTS chats(id INTEGER PRIMARY KEY,title TEXT NOT NULL,model TEXT NOT NULL DEFAULT '',created REAL NOT NULL,updated REAL NOT NULL);
                        CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY,chat_id INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,role TEXT NOT NULL,content TEXT NOT NULL,created REAL NOT NULL);
                        CREATE INDEX IF NOT EXISTS ix_messages_chat ON messages(chat_id,id);
                        CREATE TABLE IF NOT EXISTS message_attachments(id INTEGER PRIMARY KEY,message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,file_path TEXT NOT NULL);
                        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                    """)
                    self.db.commit()
                    self._settings_path = engine.DATA / "settings.json"
                    self.settings = self._load_settings()
            except Exception:
                pass
            return {"error": f"초기화에 실패했습니다: {exc}"}

    def get_attachment_image(self, raw_path):
        import mimetypes
        path = Path(str(raw_path)).resolve()
        if path.parent != (engine.DATA / "attachments").resolve() or not path.is_file():
            return ""
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if mime not in ("image/png", "image/jpeg", "image/webp") or path.stat().st_size > 20 * 1024 * 1024:
            return ""
        return "data:" + mime + ";base64," + base64.b64encode(path.read_bytes()).decode("ascii")

    def get_output_image(self, name):
        import mimetypes
        filename = Path(str(name)).name
        path = (engine.DATA / "outputs" / filename).resolve()
        if path.parent != (engine.DATA / "outputs").resolve() or not path.is_file():
            return ""
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if not mime.startswith("image/") or path.stat().st_size > 25 * 1024 * 1024:
            return ""
        return "data:" + mime + ";base64," + base64.b64encode(path.read_bytes()).decode("ascii")

    def save_settings(self, values):
        if not isinstance(values, dict):
            return {"error": "설정 형식이 올바르지 않습니다."}
        try:
            self.settings["ctx"] = max(1024, min(131072, int(values.get("ctx", self.settings["ctx"]))))
            self.settings["max_tokens"] = max(128, min(16384, int(values.get("max_tokens", self.settings["max_tokens"]))))
            self.settings["temperature"] = max(0.0, min(2.0, float(values.get("temperature", self.settings["temperature"]))))
            self.settings["theme"] = values.get("theme") if values.get("theme") in ("dark", "light", "system") else self.settings["theme"]
            engine.TUNING.update({k: self.settings[k] for k in ("ctx", "max_tokens", "temperature")})
            self._save_settings()
            return {"ok": True, "settings": dict(self.settings)}
        except (TypeError, ValueError, OSError) as exc:
            return {"error": str(exc)}

    def shutdown(self):
        with self._lock:
            jobs = list(self._jobs.values())
        for job in jobs:
            job["cancel"].set()
            pending = job.get("approval")
            if pending is not None:
                pending.decide(False)
            response = job.get("response")
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass
        self.engine.stop()
        try:
            with self._db_lock:
                self.db.close()
        except Exception:
            pass
        return {"ok": True}
