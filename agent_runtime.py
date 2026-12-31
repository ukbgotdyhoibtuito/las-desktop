from __future__ import annotations

import http.client
import json
import os
import re
import sqlite3
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path, PureWindowsPath

from PySide6.QtCore import QThread, Signal

from connectors import CONNECTOR_TOOLS
from engine_runtime import API_BASE, DATA, build_api_messages, runtime_environment, trim_messages

WORKSPACE = DATA / "workspace"
MAX_READ_BYTES = 512 * 1024
MAX_WRITE_BYTES = 512 * 1024
MAX_AGENT_STEPS = 8
MAX_TOOL_CALLS = 12
TERMINAL_TIMEOUT = 60
TERMINAL_OUTPUT_LIMIT = 16000

TEXT_EXTENSIONS = {
    ".txt", ".md", ".rst", ".py", ".pyi", ".js", ".jsx", ".ts", ".tsx",
    ".html", ".css", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg",
    ".csv", ".xml", ".sql", ".bat", ".cmd", ".ps1", ".sh", ".log",
    ".svg", ".vue", ".svelte",
}
SKIP_DIRECTORIES = {".git", "node_modules", ".venv", "__pycache__", "dist", "build"}


class ApprovalRequest:
    def __init__(self, tool_name: str, arguments: dict, summary: str, info: dict | None = None):
        self.tool_name = tool_name
        self.arguments = arguments
        self.summary = summary
        self.info = info or {}
        self.event = threading.Event()
        self.approved = False

    def decide(self, approved: bool) -> None:
        self.approved = bool(approved)
        self.event.set()


def _safe_path(raw_path: str, allow_root: bool = False) -> Path:
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    raw = str(raw_path or "").strip()
    if not raw and allow_root:
        raw = "."
    win_path = PureWindowsPath(raw)
    path = Path(raw)
    if path.is_absolute() or win_path.is_absolute() or win_path.drive or any(part == ".." for part in path.parts):
        raise ValueError("작업공간 바깥 경로 또는 상위 폴더 이동은 허용되지 않습니다.")
    root = WORKSPACE.resolve()
    candidate = (root / path).resolve()
    if candidate != root and root not in candidate.parents:
        raise ValueError("작업공간 바깥 경로는 사용할 수 없습니다.")
    return candidate


def _relative(path: Path) -> str:
    return path.resolve().relative_to(WORKSPACE.resolve()).as_posix()


def _text_file(path: Path) -> bool:
    return path.suffix.lower() in TEXT_EXTENSIONS


def _list_files(path: str = ".") -> dict:
    folder = _safe_path(path, allow_root=True)
    if not folder.exists() or not folder.is_dir():
        raise ValueError("폴더가 존재하지 않습니다.")
    results = []
    for current, dirs, files in os.walk(folder):
        dirs[:] = [name for name in dirs if name not in SKIP_DIRECTORIES and not name.startswith(".")]
        for name in dirs:
            target = Path(current) / name
            if target.is_symlink():
                continue
            results.append({"path": _relative(target), "type": "folder"})
        for name in files:
            target = Path(current) / name
            if target.is_symlink():
                continue
            results.append({
                "path": _relative(target),
                "type": "file",
                "bytes": target.stat().st_size,
                "text": _text_file(target),
            })
            if len(results) >= 200:
                return {"items": results, "truncated": True}
    return {"items": results, "truncated": False}


def _read_file(path: str) -> dict:
    target = _safe_path(path)
    if not target.is_file() or not _text_file(target):
        raise ValueError("작업공간 안의 지원되는 텍스트 파일만 읽을 수 있습니다.")
    if target.stat().st_size > MAX_READ_BYTES:
        raise ValueError("파일이 너무 큽니다. 512KB 이하의 파일만 읽을 수 있습니다.")
    try:
        content = target.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("UTF-8 텍스트 파일만 읽을 수 있습니다.") from exc
    return {"path": _relative(target), "content": content}


def _search_files(query: str, path: str = ".") -> dict:
    query = str(query or "").strip()
    if not query:
        raise ValueError("검색어가 비어 있습니다.")
    folder = _safe_path(path, allow_root=True)
    if not folder.is_dir():
        raise ValueError("검색할 폴더가 존재하지 않습니다.")
    hits = []
    scanned = 0
    for current, dirs, files in os.walk(folder):
        dirs[:] = [name for name in dirs if name not in SKIP_DIRECTORIES and not name.startswith(".")]
        for name in files:
            target = Path(current) / name
            if not _text_file(target) or target.stat().st_size > MAX_READ_BYTES:
                continue
            scanned += 1
            try:
                lines = target.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            for number, line in enumerate(lines, 1):
                if query.casefold() in line.casefold():
                    hits.append({"path": _relative(target), "line": number, "text": line[:400]})
                    if len(hits) >= 40:
                        return {"hits": hits, "scanned_files": scanned, "truncated": True}
    return {"hits": hits, "scanned_files": scanned, "truncated": False}


def _create_file(path: str, content: str) -> dict:
    target = _safe_path(path)
    if target.exists():
        raise ValueError("파일이 이미 존재합니다. 덮어쓰기는 workspace_write_file을 사용하세요.")
    if not _text_file(target):
        raise ValueError("지원되는 텍스트 확장자의 파일만 만들 수 있습니다.")
    data = str(content or "")
    if len(data.encode("utf-8")) > MAX_WRITE_BYTES:
        raise ValueError("파일 내용은 512KB 이하만 저장할 수 있습니다.")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(data, encoding="utf-8", newline="\n")
    return {"created": _relative(target), "bytes": target.stat().st_size}


def _write_file(path: str, content: str) -> dict:
    target = _safe_path(path)
    if not target.is_file() or not _text_file(target):
        raise ValueError("기존 텍스트 파일만 수정할 수 있습니다.")
    data = str(content or "")
    if len(data.encode("utf-8")) > MAX_WRITE_BYTES:
        raise ValueError("파일 내용은 512KB 이하만 저장할 수 있습니다.")
    temp = target.with_name(target.name + ".las-tmp")
    temp.write_text(data, encoding="utf-8", newline="\n")
    os.replace(temp, target)
    return {"updated": _relative(target), "bytes": target.stat().st_size}


def _delete_file(path: str) -> dict:
    target = _safe_path(path)
    if not target.is_file():
        raise ValueError("폴더가 아닌 작업공간 내부 파일만 삭제할 수 있습니다.")
    relative = _relative(target)
    target.unlink()
    return {"deleted": relative}


def _create_directory(path: str) -> dict:
    target = _safe_path(path)
    target.mkdir(parents=True, exist_ok=False)
    return {"created_directory": _relative(target)}


def _move_file(source: str, destination: str) -> dict:
    src = _safe_path(source)
    dst = _safe_path(destination)
    if not src.is_file() or not _text_file(src):
        raise ValueError("이동할 파일은 작업공간 내부의 텍스트 파일이어야 합니다.")
    if dst.exists():
        raise ValueError("대상 경로가 이미 존재합니다.")
    if not _text_file(dst):
        raise ValueError("지원되는 텍스트 확장자로 이동해야 합니다.")
    dst.parent.mkdir(parents=True, exist_ok=True)
    os.replace(src, dst)
    return {"moved_from": _relative(src), "moved_to": _relative(dst)}


def _run_terminal(command: str, cwd: str = ".") -> dict:
    command = str(command or "").strip()
    if not command or len(command) > 4000:
        raise ValueError("명령은 1~4000자여야 합니다.")
    folder = _safe_path(cwd, allow_root=True)
    if not folder.is_dir():
        raise ValueError("실행할 작업 폴더가 존재하지 않습니다.")
    if sys.platform == "win32":
        args = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command]
    else:
        args = ["/bin/sh", "-c", command]
    process = subprocess.Popen(
        args, cwd=str(folder), env=runtime_environment(), stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        stdout, stderr = process.communicate(timeout=TERMINAL_TIMEOUT)
    except subprocess.TimeoutExpired:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            process.kill()
        process.communicate()
        return {"error": f"{TERMINAL_TIMEOUT}초를 넘겨 명령을 중단했습니다."}

    def trim(text: str) -> str:
        return text if len(text) <= TERMINAL_OUTPUT_LIMIT else text[:TERMINAL_OUTPUT_LIMIT] + "\n…(출력이 길어 잘렸습니다)"

    return {"exit_code": process.returncode, "stdout": trim(stdout), "stderr": trim(stderr)}


def _memory_db() -> sqlite3.Connection:
    connection = sqlite3.connect(DATA / "studio.sqlite3", timeout=10)
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_memory(
            id INTEGER PRIMARY KEY,
            category TEXT NOT NULL,
            content TEXT NOT NULL,
            created REAL NOT NULL,
            updated REAL NOT NULL
        )"""
    )
    connection.commit()
    return connection


def _list_memory(category: str = "") -> dict:
    db = _memory_db()
    try:
        if category.strip():
            rows = db.execute(
                "SELECT id,category,content,updated FROM agent_memory WHERE category=? ORDER BY updated DESC LIMIT 50",
                (category.strip(),),
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT id,category,content,updated FROM agent_memory ORDER BY updated DESC LIMIT 50"
            ).fetchall()
        return {"memories": [{"id": r[0], "category": r[1], "content": r[2], "updated": r[3]} for r in rows]}
    finally:
        db.close()


def _save_memory(category: str, content: str) -> dict:
    category = str(category or "general").strip()[:40] or "general"
    content = str(content or "").strip()
    if not content or len(content) > 2000:
        raise ValueError("메모리는 1~2000자여야 합니다.")
    db = _memory_db()
    try:
        now = time.time()
        cursor = db.execute(
            "INSERT INTO agent_memory(category,content,created,updated) VALUES(?,?,?,?)",
            (category, content, now, now),
        )
        db.commit()
        return {"saved_memory_id": cursor.lastrowid, "category": category}
    finally:
        db.close()


def _delete_memory(memory_id: int) -> dict:
    db = _memory_db()
    try:
        cursor = db.execute("DELETE FROM agent_memory WHERE id=?", (int(memory_id),))
        if cursor.rowcount == 0:
            raise ValueError("해당 메모리를 찾지 못했습니다.")
        db.commit()
    finally:
        db.close()
    return {"deleted_memory_id": int(memory_id)}


TOOL_SPECS = [
    ("workspace_list", "작업공간 파일과 폴더 목록을 확인합니다.", {"path": {"type": "string", "description": "상대 폴더 경로. 기본값은 ."}} , ["path"]),
    ("workspace_read_file", "작업공간 내부 텍스트 파일을 읽습니다.", {"path": {"type": "string"}} , ["path"]),
    ("workspace_search", "작업공간 텍스트 파일에서 검색어를 찾습니다.", {"query": {"type": "string"}, "path": {"type": "string"}}, ["query"]),
    ("workspace_create_file", "새 텍스트 파일을 만듭니다. 사용자 승인이 필요합니다.", {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
    ("workspace_write_file", "기존 텍스트 파일을 덮어씁니다. 사용자 승인이 필요합니다.", {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
    ("workspace_delete_file", "작업공간 내부 파일을 삭제합니다. 사용자 승인이 필요합니다.", {"path": {"type": "string"}}, ["path"]),
    ("workspace_create_directory", "새 폴더를 만듭니다. 사용자 승인이 필요합니다.", {"path": {"type": "string"}}, ["path"]),
    ("workspace_move_file", "작업공간 내부 텍스트 파일을 이동합니다. 사용자 승인이 필요합니다.", {"source": {"type": "string"}, "destination": {"type": "string"}}, ["source", "destination"]),
    ("image_generate", "로컬 이미지 모델로 그림을 생성해 라이브러리에 저장합니다. 영어 프롬프트가 잘 맞습니다. 실행할 때마다 사용자 승인이 필요합니다. 수 분 걸릴 수 있습니다.", {"prompt": {"type": "string"}, "negative_prompt": {"type": "string"}, "width": {"type": "integer", "description": "256~1024, 기본 512"}, "height": {"type": "integer", "description": "256~1024, 기본 512"}}, ["prompt"]),
    ("terminal_run", "작업공간 폴더에서 터미널 명령을 실행합니다. 실행할 때마다 사용자 승인이 필요합니다. 60초 제한.", {"command": {"type": "string"}, "cwd": {"type": "string", "description": "작업공간 안의 상대 폴더. 기본값은 ."}}, ["command"]),
    ("memory_list", "저장된 로컬 에이전트 메모리를 조회합니다.", {"category": {"type": "string"}}, []),
    ("memory_save", "로컬 에이전트 메모리를 저장합니다. 사용자 승인이 필요합니다.", {"category": {"type": "string"}, "content": {"type": "string"}}, ["category", "content"]),
    ("memory_delete", "저장된 로컬 에이전트 메모리를 삭제합니다. 사용자 승인이 필요합니다.", {"memory_id": {"type": "integer"}}, ["memory_id"]),
]

MUTATING_TOOLS = {
    "workspace_create_file", "workspace_write_file", "workspace_delete_file",
    "workspace_create_directory", "workspace_move_file", "memory_save", "memory_delete", "terminal_run", "image_generate",
}

TOOL_LABELS = {
    "workspace_list": "폴더 목록 보기", "workspace_read_file": "파일 읽기", "workspace_search": "파일 검색",
    "workspace_create_file": "새 파일 만들기", "workspace_write_file": "파일 수정(덮어쓰기)",
    "workspace_delete_file": "파일 삭제", "workspace_create_directory": "폴더 만들기",
    "workspace_move_file": "파일 이동", "terminal_run": "터미널 명령 실행", "image_generate": "이미지 생성",
    "memory_list": "메모리 조회", "memory_save": "메모리 저장", "memory_delete": "메모리 삭제",
    **{spec[0]: label for spec, label, _ in CONNECTOR_TOOLS.values()},
}


def tool_target(name: str, args: dict) -> str:
    if any(name == spec[0] for spec, _, _ in CONNECTOR_TOOLS.values()):
        return " ".join(str(value) for value in args.values())
    if name == "workspace_move_file":
        return f"{args.get('source', '')} → {args.get('destination', '')}"
    if name == "terminal_run":
        return str(args.get("command", ""))
    if name == "image_generate":
        return "작업공간/outputs/ (생성된 PNG 파일)"
    if name == "workspace_search":
        return f"\"{args.get('query', '')}\" in {args.get('path') or '.'}"
    if name.startswith("memory_"):
        return str(args.get("content") or args.get("category") or args.get("memory_id") or "")
    return str(args.get("path") or ".")


def _image_generate(arguments: dict, on_progress=None, cancel=None) -> dict:
    from imagegen_runtime import generate_image, list_image_models
    models = sorted(list_image_models(), key=lambda p: p.stat().st_mtime, reverse=True)
    if not models:
        return {"error": "받아 둔 이미지 모델이 없습니다. 사용자가 '이미지 생성' 화면에서 모델을 먼저 받아야 합니다."}
    path = generate_image(arguments["prompt"], models[0], arguments.get("negative_prompt", ""),
                          arguments.get("width", 512), arguments.get("height", 512),  # 스텝은 이미지 모델에 맞는 값을 쓴다
                          on_progress=on_progress, cancel=cancel)
    return {"saved": f"outputs/{path.name}", "model": models[0].name, "note": "라이브러리에서 볼 수 있습니다."}


def execute_tool(name: str, arguments: dict, on_progress=None, cancel=None, connectors: tuple[str, ...] = ()) -> dict:
    dispatch = {
        "workspace_list": lambda: _list_files(arguments.get("path", ".")),
        "workspace_read_file": lambda: _read_file(arguments["path"]),
        "workspace_search": lambda: _search_files(arguments["query"], arguments.get("path", ".")),
        "workspace_create_file": lambda: _create_file(arguments["path"], arguments["content"]),
        "workspace_write_file": lambda: _write_file(arguments["path"], arguments["content"]),
        "workspace_delete_file": lambda: _delete_file(arguments["path"]),
        "workspace_create_directory": lambda: _create_directory(arguments["path"]),
        "workspace_move_file": lambda: _move_file(arguments["source"], arguments["destination"]),
        "image_generate": lambda: _image_generate(arguments, on_progress, cancel),
        "terminal_run": lambda: _run_terminal(arguments["command"], arguments.get("cwd", ".")),
        "memory_list": lambda: _list_memory(arguments.get("category", "")),
        "memory_save": lambda: _save_memory(arguments["category"], arguments["content"]),
        "memory_delete": lambda: _delete_memory(arguments["memory_id"]),
    }
    for key in connectors:
        if key in CONNECTOR_TOOLS:
            spec, _, run = CONNECTOR_TOOLS[key]
            dispatch[spec[0]] = lambda run=run: run(arguments)
    if name not in dispatch:
        raise ValueError("허용되지 않은 도구입니다.")
    return dispatch[name]()


def approval_info(name: str, args: dict) -> dict:
    """승인 창에 작업 대상과 실행 내용을 구체적으로 표시한다."""
    label = TOOL_LABELS.get(name, name)
    target = tool_target(name, args)
    detail = ""
    impact = "작업공간 내부에서 수행되는 작업입니다."
    risky = False

    if name == "workspace_create_file":
        content = str(args.get("content", ""))
        size = len(content.encode("utf-8"))
        detail = f"작업: 새 텍스트 파일 생성\n내용 크기: {size:,}바이트\n최대 허용 크기: 512KB\n\n생성할 내용:\n{content[:1800]}"
        if len(content) > 1800:
            detail += "\n… (일부 내용만 표시)"
        impact = "지정한 경로에 새 파일을 만듭니다. 상위 폴더가 없으면 함께 생성합니다. 같은 경로에 파일이 이미 있으면 실행되지 않습니다."
    elif name == "workspace_write_file":
        content = str(args.get("content", ""))
        size = len(content.encode("utf-8"))
        detail = f"작업: 기존 파일 전체 덮어쓰기\n새 내용 크기: {size:,}바이트\n최대 허용 크기: 512KB\n\n기록할 내용:\n{content[:1800]}"
        if len(content) > 1800:
            detail += "\n… (일부 내용만 표시)"
        impact = "기존 파일의 내용 전체가 새 내용으로 교체됩니다. 기존 내용을 보존하거나 일부만 수정하는 방식이 아닙니다."
        risky = True
    elif name == "workspace_delete_file":
        detail = "작업: 지정한 파일 1개 삭제\n삭제 범위: 파일 자체만 (폴더 삭제는 지원하지 않음)"
        impact = "파일이 작업공간에서 영구 삭제됩니다. 앱에서 되돌리기 기능을 제공하지 않습니다."
        risky = True
    elif name == "workspace_create_directory":
        parent = str(Path(str(args.get("path", ""))).parent).replace("\\\\", "/")
        detail = f"작업: 새 폴더 생성\n상위 경로: {parent if parent != '.' else '작업공간 루트'}\n기존 경로가 있으면 생성되지 않습니다."
        impact = "작업공간 안에 새 폴더를 만듭니다. 기존 폴더나 파일은 변경하지 않습니다."
    elif name == "workspace_move_file":
        detail = f"작업: 텍스트 파일 이동 및 이름 변경 가능\n출발 경로: {args.get('source', '')}\n도착 경로: {args.get('destination', '')}\n도착 경로의 상위 폴더가 없으면 함께 생성합니다."
        impact = "원본 파일이 도착 경로로 이동합니다. 복사본을 만드는 작업이 아니며, 도착 경로가 이미 존재하면 실행되지 않습니다."
    elif name == "terminal_run":
        folder = str(args.get("cwd") or ".")
        command = str(args.get("command", ""))
        detail = f"실행 위치: 작업공간/{folder}\n실행 셸: {'PowerShell' if sys.platform == 'win32' else '/bin/sh'}\n제한 시간: {TERMINAL_TIMEOUT}초\n명령 길이: {len(command):,}/4,000자\n\n실행할 명령:\n{command[:2400]}"
        if len(command) > 2400:
            detail += "\n… (명령 일부만 표시)"
        impact = "작업공간 폴더에서 시작하지만 명령 자체는 컴퓨터의 다른 파일·프로그램·네트워크에 접근할 수 있습니다. 명령을 확인한 뒤 허용하세요."
        risky = True
    elif name == "image_generate":
        prompt = str(args.get("prompt", "")).strip()
        negative = str(args.get("negative_prompt", "")).strip()
        try:
            from imagegen_runtime import default_params, list_image_models
            models = sorted(list_image_models(), key=lambda p: p.stat().st_mtime, reverse=True)
            model_name = models[0].name if models else "설치된 이미지 모델 없음"
            defaults = default_params(models[0]) if models else {"steps": 20, "cfg": 7.0}
        except Exception:
            model_name = "모델 정보를 확인할 수 없음"
            defaults = {"steps": 20, "cfg": 7.0}
        width = max(256, min(1024, int(args.get("width", 512) or 512))) // 64 * 64
        height = max(256, min(1024, int(args.get("height", 512) or 512))) // 64 * 64
        steps = defaults["steps"]
        cfg = args.get("cfg", defaults["cfg"])
        seed = args.get("seed", -1)
        detail = (
            f"사용 모델: {model_name}\n"
            f"생성 크기: {width} × {height}px\n"
            f"생성 단계(Steps): {steps}단계\n"
            f"CFG Scale: {cfg}\n"
            f"Seed: {'자동 생성' if str(seed) == '-1' else seed}\n"
            f"네거티브 프롬프트: {negative if negative else '없음'}\n"
            f"프롬프트: {prompt[:1800]}"
        )
        if len(prompt) > 1800:
            detail += "\n… (프롬프트 일부만 표시)"
        impact = "이미지 생성 엔진을 실행해 GPU 또는 CPU 자원을 사용합니다. 생성된 PNG 파일은 앱의 outputs 폴더에 저장되며 라이브러리에서 확인할 수 있습니다. 모델에 따라 수 분 이상 걸릴 수 있습니다."
    elif name == "memory_save":
        category = str(args.get("category") or "general").strip()[:40] or "general"
        content = str(args.get("content", "")).strip()
        detail = f"저장 분류: {category}\n내용 길이: {len(content)}자 (최대 2,000자)\n\n저장할 메모리:\n{content[:1800]}"
        if len(content) > 1800:
            detail += "\n… (일부 내용만 표시)"
        impact = "앱 내부 SQLite 메모리 데이터베이스에 새 메모리 항목을 추가합니다. 기존 메모리는 수정하지 않습니다."
    elif name == "memory_delete":
        memory_id = args.get("memory_id")
        detail = f"삭제할 메모리 ID: {memory_id}\n작업: 해당 ID의 메모리 항목 1개 삭제"
        try:
            db = _memory_db()
            try:
                row = db.execute("SELECT category, content FROM agent_memory WHERE id=?", (int(memory_id),)).fetchone()
            finally:
                db.close()
            if row:
                detail += f"\n분류: {row[0]}\n내용:\n{str(row[1])[:1200]}"
                if len(str(row[1])) > 1200:
                    detail += "\n… (일부 내용만 표시)"
            else:
                detail += "\n해당 ID의 메모리를 찾을 수 없습니다. 실행 시 오류가 발생할 수 있습니다."
        except Exception:
            detail += "\n메모리의 실제 내용을 불러오지 못했습니다."
        impact = "선택한 메모리 항목이 앱 내부 데이터베이스에서 영구 삭제됩니다."
        risky = True

    return {"label": label, "target": target, "detail": detail, "impact": impact, "risky": risky}


def approval_summary(name: str, args: dict) -> str:
    info = approval_info(name, args)
    text = f"{info['label']}\n대상: {info['target']}\n{info['impact']}"
    return text + (f"\n\n{info['detail']}" if info["detail"] else "")


ANSWER_MARK = '{"type": "answer"}'


def system_prompt(connectors: tuple[str, ...] = ()) -> str:
    """JSON 사용법과 도구 목록. 모델 종류와 상관없이 똑같이 쓴다."""
    lines = [f"- {name}({', '.join(properties)}): {description}" for name, description, properties, _ in
             TOOL_SPECS + [CONNECTOR_TOOLS[key][0] for key in connectors if key in CONNECTOR_TOOLS]]
    return ('도구를 쓰려면 이 JSON 하나만 출력하세요.\n'
            '{"type": "tool", "tool": "도구 이름", "arguments": {}}\n'
            f'답변할 때는 첫 줄에 {ANSWER_MARK} 를 쓰고 그 아래에 답변을 쓰세요.\n\n'
            '도구 목록:\n' + "\n".join(lines))


def task_history(messages: list[dict]) -> list[dict]:
    """저장된 대화를 모델에게 줄 형태로 바꾼다. 지난 도구 호출과 결과도 함께 넣는다."""
    history = []
    for source, item in zip(messages, build_api_messages(messages)):
        if item.get("role") == "assistant":
            for step in source.get("steps") or []:
                if step.get("call"):
                    history.append({"role": "assistant", "content": json.dumps(step["call"], ensure_ascii=False)})
                    history.append({"role": "user", "content": json.dumps(
                        {"type": "tool_result", "tool": step["call"]["tool"], "result": step.get("result")},
                        ensure_ascii=False)})
            item = {**item, "content": f"{ANSWER_MARK}\n{item['content']}"}
        history.append(item)
    return history


def parse_reply(content: str) -> tuple[dict | None, str]:
    """(도구 호출, 글)을 돌려준다. 도구 호출이 아니면 글이 최종 답변이다."""
    text = content.strip()
    for match in re.finditer(r"\{", text):
        try:
            data, _ = json.JSONDecoder().raw_decode(text[match.start():])
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("type") == "tool":
            note = re.sub(r'\{\s*"type"\s*:\s*"answer"\s*\}|```(?:json)?', "", text[:match.start()])
            return data, note.strip()
    answer = re.sub(r'^(?:```(?:json)?\s*)?\{\s*"type"\s*:\s*"answer"\s*\}(?:\s*```)?', "", text).strip()
    if len(re.findall(r"^```", answer, flags=re.M)) % 2 and answer.endswith("```"):
        answer = answer[:-3].rstrip()  # 짝 없는 펜스는 빈 코드 블록이 된다
    return None, answer


class AgentWorker(QThread):
    activity = Signal(str)
    thought = Signal(str)
    tool_event = Signal(dict)
    approval_requested = Signal(object)
    completed = Signal(str)
    failed = Signal(str)

    def __init__(self, messages: list[dict], connectors: tuple[str, ...] = ()):
        super().__init__()
        self.messages = messages
        self.connectors = tuple(connectors)
        self.cancel_event = threading.Event()

    def stop(self) -> None:
        self.cancel_event.set()

    def _request_completion(self, messages: list[dict]) -> str:
        payload = {"model": "local-ai-studio", "messages": messages, "temperature": 0.15, "stream": False}
        base = urllib.parse.urlsplit(API_BASE)
        connection = http.client.HTTPConnection(base.hostname, base.port, timeout=240)
        outcome: dict = {}
        finished = threading.Event()

        def fetch() -> None:
            try:
                connection.request("POST", "/v1/chat/completions", json.dumps(payload).encode("utf-8"),
                                   {"Content-Type": "application/json"})
                response = connection.getresponse()
                outcome["status"], outcome["body"] = response.status, response.read()
            except Exception as exc:
                outcome["error"] = exc
            finally:
                finished.set()

        # 응답을 기다리는 동안에도 중지를 바로 받도록 요청은 따로 돌린다
        threading.Thread(target=fetch, daemon=True).start()
        while not finished.wait(0.1):
            if self.cancel_event.is_set():
                sock = connection.sock
                if sock:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)  # 연결이 끊기면 엔진도 생성을 멈춘다
                    except OSError:
                        pass
                connection.close()
                return ""
        connection.close()
        if "error" in outcome:
            raise outcome["error"]
        body = outcome["body"].decode("utf-8", "replace")
        if outcome["status"] >= 400:
            raise RuntimeError(f"로컬 모델 엔진 오류 ({outcome['status']}): {body[:1000]}")
        result = json.loads(body)
        choices = result.get("choices") or []
        if not choices:
            raise RuntimeError("모델이 응답을 반환하지 않았습니다.")
        return (choices[0].get("message") or {}).get("content") or ""

    def run(self) -> None:
        WORKSPACE.mkdir(parents=True, exist_ok=True)
        prompt = system_prompt(self.connectors)
        messages = [{"role": "system", "content": prompt}]
        # 시스템 프롬프트와 이번 턴에 쌓일 도구 결과만큼만 비워 둔다
        messages.extend(trim_messages(task_history(self.messages), reserve=int(len(prompt) / 1.5) + 600))
        tool_count = 0
        denied: set[str] = set()
        try:
            for step in range(MAX_AGENT_STEPS):
                if self.cancel_event.is_set():
                    self.completed.emit("태스크를 중지했습니다.")
                    return
                self.activity.emit("thinking")
                content = self._request_completion(messages)
                if self.cancel_event.is_set():
                    self.completed.emit("태스크를 중지했습니다.")
                    return
                call, text = parse_reply(content.replace("<think>", "").replace("</think>", ""))
                if not call:
                    self.completed.emit(text or "모델이 텍스트 응답을 반환하지 않았습니다.")
                    return
                messages.append({"role": "assistant", "content": content})
                if text:
                    self.thought.emit(text[:240])

                if self.cancel_event.is_set():
                    self.completed.emit("태스크를 중지했습니다.")
                    return
                tool_count += 1
                if tool_count > MAX_TOOL_CALLS:
                    self.completed.emit("이번 요청의 도구 실행 한도에 도달했습니다. 작업을 나누어 다시 요청해 주세요.")
                    return
                name = str(call.get("tool", ""))
                arguments = call.get("arguments") or {}
                event = {"id": f"{tool_count}", "name": name, "label": TOOL_LABELS.get(name, name), "target": "", "state": "running", "note": ""}
                try:
                    if not isinstance(arguments, dict):
                        raise ValueError("도구 인수는 JSON 객체여야 합니다.")
                    event["target"] = tool_target(name, arguments)
                    signature = name + json.dumps(arguments, sort_keys=True, ensure_ascii=False)
                    if name in MUTATING_TOOLS:
                        if signature in denied:
                            result = {"cancelled": True, "message": "이미 거부된 요청입니다. 같은 작업을 다시 요청하지 말고 다른 방법을 찾으세요."}
                            event["state"] = "denied"
                            event["note"] = "이미 거부한 요청이라 다시 묻지 않았습니다."
                        else:
                            event["state"] = "waiting"
                            self.tool_event.emit(dict(event))
                            approval = ApprovalRequest(name, arguments, approval_summary(name, arguments),
                                                       approval_info(name, arguments))
                            self.activity.emit("사용자 승인을 기다리고 있습니다…")
                            self.approval_requested.emit(approval)
                            if not approval.event.wait(300):
                                result = {"error": "사용자 승인 대기 시간이 초과되었습니다."}
                            elif not approval.approved:
                                denied.add(signature)
                                result = {"cancelled": True, "message": (
                                    "사용자가 이 작업을 거부했습니다. 같은 작업을 다시 요청하지 마세요. "
                                    "이 권한 없이 가능한 대체 방법으로 계획을 고치거나, 불가능하면 사용자에게 설명하세요.")}
                                event["state"] = "denied"
                            else:
                                event["state"] = "running"
                                self.tool_event.emit(dict(event))
                                def progress(done: int, total: int) -> None:
                                    event["note"] = f"생성 중 {done}/{total}단계"
                                    self.tool_event.emit(dict(event))

                                result = execute_tool(name, arguments, progress, self.cancel_event)
                                event["note"] = ""
                    else:
                        self.tool_event.emit(dict(event))
                        result = execute_tool(name, arguments, connectors=self.connectors)
                    if name == "image_generate" and isinstance(result, dict) and result.get("saved"):
                        event["image"] = result["saved"]
                except Exception as exc:
                    result = {"error": str(exc)}
                if "error" in result:
                    event["state"] = "error"
                    event["note"] = str(result["error"])[:300]
                elif event["state"] not in ("denied",):
                    event["state"] = "done"
                    if name == "terminal_run":
                        event["note"] = f"종료 코드 {result.get('exit_code')}"
                event["call"] = {"type": "tool", "tool": name, "arguments": arguments}
                event["result"] = json.dumps(result, ensure_ascii=False)[:400]  # 기록에는 앞부분만 남긴다
                self.tool_event.emit(dict(event))
                messages.append({"role": "user", "content": json.dumps(
                    {"type": "tool_result", "tool": name, "result": result}, ensure_ascii=False)})
                if "error" in result:
                    self.activity.emit(f"도구 오류: {result['error']}")
                elif result.get("cancelled"):
                    self.activity.emit("사용자가 작업을 거부했습니다.")
                else:
                    self.activity.emit(f"도구 실행 완료: {name}")
            self.completed.emit("최대 작업 단계에 도달했습니다. 남은 작업이 있으면 이어서 요청해 주세요.")
        except Exception as exc:
            self.failed.emit(str(exc))
