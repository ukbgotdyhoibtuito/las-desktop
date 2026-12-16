"""assets/app.ico 를 만든다 (exe 파일 아이콘용). 아이콘 그림을 바꾸면 이 스크립트를 다시 실행해 커밋한다.

    python scripts/make_icon.py
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtGui import QGuiApplication  # noqa: E402

from app_icon import ICON_SIZES, draw_brand_pixmap  # noqa: E402


def main() -> None:
    app = QGuiApplication([])  # noqa: F841 (QPixmap 에 필요)
    out = Path(__file__).resolve().parent.parent / "assets"
    out.mkdir(exist_ok=True)
    draw_brand_pixmap(256).save(str(out / "app.png"))
    try:
        from PIL import Image
        Image.open(out / "app.png").save(out / "app.ico", sizes=[(s, s) for s in ICON_SIZES])
    except ImportError:
        # Pillow 가 없으면 Qt 의 ico 저장을 쓴다 (단일 크기)
        draw_brand_pixmap(256).save(str(out / "app.ico"), "ICO")
    print("saved:", out / "app.ico")


if __name__ == "__main__":
    main()
