"""pywebview 기반 HTML/CSS/JavaScript 데스크톱 진입점."""
from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

import webview

from engine_core import DATA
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


def main():
    unblock_own_files()
    api = DesktopAPI()
    ui = Path(__file__).resolve().parent / "webui" / "index.html"
    if not ui.is_file():
        raise RuntimeError(f"웹 프론트엔드 파일을 찾을 수 없습니다: {ui}")
    window = webview.create_window(
        "✳ Local AI Studio",
        "webui/index.html",
        js_api=api,
        width=1440,
        height=900,
        min_size=(960, 640),
        text_select=True,
        background_color="#121316",
    )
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
