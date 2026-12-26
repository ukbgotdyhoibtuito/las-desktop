"""pywebview 기반 HTML/CSS/JavaScript 데스크톱 진입점."""
from __future__ import annotations

import ctypes
import os
import shutil
import sys
import threading
from pathlib import Path

import webview

import web_updater
from desktop_shortcut import ensure_desktop_shortcut
from web_engine import DATA
from web_backend import DesktopAPI


def unblock_own_files():
    """인터넷에서 받은 ZIP을 풀면 DLL에 차단 표시가 붙어 .NET이 못 읽는다. 앱 자체 파일만 푼다."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    for dll in (Path(sys.executable).parent / "_internal").rglob("*.dll"):
        try:
            os.remove(f"{dll}:Zone.Identifier")
        except OSError:
            pass  # 표시가 없거나 쓰기 권한이 없는 경우


class AppAPI(DesktopAPI):
    """창 제목 표시줄 색과 앱 업데이트를 더한 API."""

    _window = None  # 밑줄 이름은 화면 쪽에 노출되지 않는다

    def window_theme(self, theme):
        if sys.platform != "win32" or self._window is None:
            return {"ok": False}
        try:
            hwnd = ctypes.c_void_p(int(self._window.native.Handle.ToInt64()))
            dark = theme != "light"
            # 20: 어두운 제목 표시줄, 35: 표시줄 색 (0x00BBGGRR, Windows 11)
            for attribute, value in ((20, int(dark)), (35, 0x1C1918 if dark else 0xF8F6F5)):
                data = ctypes.c_int(value)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(data), 4)
        except Exception:
            return {"ok": False}
        return {"ok": True}

    def update_check(self):
        current = web_updater.current_build()
        if not web_updater.can_update():
            return {"current": current, "message": "소스로 실행 중이라 앱 내 업데이트를 쓸 수 없어요."}
        try:
            release = web_updater.latest_release()
            latest = release["build"]
        except Exception as exc:
            return {"current": current, "message": f"업데이트를 확인하지 못했어요: {exc}"}
        if latest <= current:
            return {"current": current, "message": "이미 최신 버전이에요."}
        return {"current": current, "latest": latest, "size": release["size"], "message": f"새 빌드 {latest}이 있어요."}

    def __init__(self):
        super().__init__()
        self._update_lock = threading.RLock()
        self._update_state = {"running": False, "done": False, "error": "", "percent": 0, "message": "업데이트 확인 가능"}

    def settings_info(self):
        return {"data_path": str(DATA), "workspace_path": str(DATA / "workspace")}

    def choose_project_folder(self):
        if self._window is None:
            return {"error": "앱 창을 찾을 수 없습니다."}
        try:
            selected = self._window.create_file_dialog(webview.FOLDER_DIALOG, allow_multiple=False)
            if not selected:
                return {"cancelled": True}
            return self.import_project_folder(selected[0])
        except Exception as exc:
            return {"error": f"폴더를 선택하지 못했습니다: {exc}"}

    def reset_data(self):
        with self._update_lock:
            if self._update_state.get("running"):
                return {"error": "업데이트 중에는 데이터를 초기화할 수 없습니다."}
        return super().reset_data()

    def current_build(self):
        return web_updater.current_build()

    def version_info(self):
        build = web_updater.current_build()
        return {"qt": "1.0.0", "web": "1.0.0", "channel": "Web UI", "build": build}

    def update_start(self):
        with self._update_lock:
            if self._update_state["running"]:
                return {"ok": True}
            self._update_state = {"running": True, "done": False, "error": "", "percent": 0, "message": "업데이트를 준비하고 있습니다."}
        def run_update():
            try:
                release = web_updater.latest_release()
                if release["build"] <= web_updater.current_build():
                    raise RuntimeError("이미 최신 버전입니다.")
                def progress(percent, message):
                    with self._update_lock:
                        self._update_state.update(percent=percent, message=message)
                web_updater.download_and_launch(release, progress)
                with self._update_lock:
                    self._update_state.update(running=False, done=True, percent=100, message="업데이트 파일을 적용하고 앱을 다시 시작합니다.")
                threading.Timer(1.0, self._window.destroy).start()
            except Exception as exc:
                with self._update_lock:
                    self._update_state.update(running=False, done=False, error=str(exc), message="업데이트에 실패했습니다.")
        threading.Thread(target=run_update, name="LocalAIStudioUpdater", daemon=True).start()
        return {"ok": True}

    def update_status(self):
        with self._update_lock:
            return dict(self._update_state)


def main():
    unblock_own_files()
    ensure_desktop_shortcut()
    reset_marker = DATA / ".reset-webview-on-next-start"
    if reset_marker.is_file():
        try:
            shutil.rmtree(DATA / "webview", ignore_errors=True)
            reset_marker.unlink(missing_ok=True)
        except OSError:
            pass
    api = AppAPI()
    ui = Path(__file__).resolve().parent / "webui" / "index.html"
    if not ui.is_file():
        raise RuntimeError(f"웹 프론트엔드 파일을 찾을 수 없습니다: {ui}")
    window = webview.create_window(
        "Local AI Studio",
        "webui/index.html",
        js_api=api,
        width=1440,
        height=900,
        min_size=(960, 640),
        text_select=True,
        background_color="#121316",
    )
    api._window = window
    window.events.shown += lambda: api.window_theme(api.settings.get("theme", "dark"))
    try:
        webview.start(gui="edgechromium", debug=False, private_mode=False, storage_path=str(DATA / "webview"))
    except Exception as exc:
        try:
            ctypes.windll.user32.MessageBoxW(
                0,
                "데스크톱 화면을 시작하지 못했습니다. Microsoft Edge WebView2 Runtime 설치 상태를 확인해 주세요.\\n\\n" + str(exc),
                "Local AI Studio",
                0x10,
            )
        except Exception:
            pass
        raise
    finally:
        api.shutdown()


if __name__ == "__main__":
    main()
