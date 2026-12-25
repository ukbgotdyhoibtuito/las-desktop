"""pywebview 기반 HTML/CSS/JavaScript 데스크톱 진입점."""
from __future__ import annotations

import os
from pathlib import Path

import webview

from engine_runtime import DATA
from web_backend import DesktopAPI


def main():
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
    finally:
        api.shutdown()


if __name__ == "__main__":
    main()
