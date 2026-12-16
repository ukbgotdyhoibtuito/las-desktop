"""Local AI Studio 앱 아이콘: 파란 배경 + 흰색 ✳ (웹 파비콘은 흰 배경 + 파란 ✳ 로 일부러 반대).

색은 테마와 상관없이 고정이고, 글꼴 글리프 대신 선으로 그려서 어떤 Windows 글꼴에서도 같은 모양입니다.
창/작업표시줄 아이콘(las_desktop.py)과 exe 파일 아이콘(scripts/make_icon.py)이 이 그림을 함께 씁니다.
"""
import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

BRAND_BG = "#2f5bea"
BRAND_FG = "#ffffff"
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)


def draw_brand_pixmap(size: int = 256) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    k = size / 128
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(BRAND_BG))
    painter.drawRoundedRect(4 * k, 4 * k, 120 * k, 120 * k, 28 * k, 28 * k)
    # 실제 ✳ 글리프처럼 끝이 평평하고 가는 선 (작은 크기에서도 보이도록 최소 두께 1.6px)
    pen = QPen(QColor(BRAND_FG), max(5.5 * k, 1.6))
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    painter.setPen(pen)
    center, radius = 64 * k, 37 * k
    for i in range(4):  # 8갈래: 0°, 45°, 90°, 135° 선 4개
        angle = math.radians(i * 45)
        dx, dy = radius * math.cos(angle), radius * math.sin(angle)
        painter.drawLine(QPointF(center - dx, center - dy), QPointF(center + dx, center + dy))
    painter.end()
    return pixmap


def make_brand_icon() -> QIcon:
    icon = QIcon()
    for size in ICON_SIZES:
        icon.addPixmap(draw_brand_pixmap(size))
    return icon
