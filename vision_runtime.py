from __future__ import annotations

import uuid
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QRect
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPen
from PySide6.QtWidgets import QApplication, QWidget

from engine_runtime import DATA


ATTACHMENTS = DATA / "attachments"
MAX_IMAGE_BYTES = 24 * 1024 * 1024
MAX_IMAGE_PIXELS = 36_000_000
MAX_IMAGE_EDGE = 6000


def import_image(path: str | Path) -> Path:
    source = Path(path)
    if not source.is_file():
        raise RuntimeError("선택한 이미지 파일을 찾을 수 없습니다.")
    if source.stat().st_size > MAX_IMAGE_BYTES:
        raise RuntimeError("이미지 파일은 24MB 이하만 첨부할 수 있습니다.")

    reader = QImageReader(str(source))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and size.width() * size.height() > MAX_IMAGE_PIXELS:
        raise RuntimeError("이미지 해상도가 너무 큽니다. 더 작은 이미지를 선택하세요.")

    image = reader.read()
    if image.isNull():
        raise RuntimeError("이미지를 읽을 수 없습니다. 지원되는 PNG, JPG, WEBP, BMP 파일인지 확인하세요.")
    if image.width() * image.height() > MAX_IMAGE_PIXELS:
        raise RuntimeError("이미지 해상도가 너무 큽니다. 더 작은 이미지를 선택하세요.")
    if image.width() > MAX_IMAGE_EDGE or image.height() > MAX_IMAGE_EDGE:
        image = image.scaled(
            MAX_IMAGE_EDGE, MAX_IMAGE_EDGE,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )

    ATTACHMENTS.mkdir(parents=True, exist_ok=True)
    destination = ATTACHMENTS / f"{uuid.uuid4().hex}.png"
    if not image.save(str(destination), "PNG", 6):
        raise RuntimeError("앱 내부 첨부 폴더에 이미지를 저장하지 못했습니다.")
    return destination


class ScreenCaptureOverlay(QWidget):
    captured = Signal(str)
    cancelled = Signal()

    def __init__(self):
        super().__init__(None)
        self.screen = QApplication.primaryScreen()
        if self.screen is None:
            raise RuntimeError("화면 캡처에 사용할 모니터를 찾지 못했습니다.")
        self.origin = None
        self.current = None
        self.setGeometry(self.screen.geometry())
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 110))
        if self.origin is not None and self.current is not None:
            selection = QRect(self.origin, self.current).normalized()
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            painter.fillRect(selection, Qt.GlobalColor.transparent)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            painter.setPen(QPen(QColor(90, 150, 255), 2))
            painter.drawRect(selection)
            painter.setPen(QColor(255, 255, 255))
            painter.drawText(selection.adjusted(8, 8, -8, -8).topLeft(), "선택한 영역 캡처 · 놓으면 확정")
        else:
            painter.setPen(QColor(255, 255, 255))
            painter.drawText(20, 34, "드래그하여 분석할 화면 영역을 선택하세요 · ESC 취소")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.origin = event.position().toPoint()
            self.current = self.origin
            self.update()

    def mouseMoveEvent(self, event):
        if self.origin is not None:
            self.current = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.origin is None:
            return
        self.current = event.position().toPoint()
        selection = QRect(self.origin, self.current).normalized()
        if selection.width() < 8 or selection.height() < 8:
            self.cancelled.emit()
            self.close()
            return

        self.hide()
        QApplication.processEvents()
        screen_geo = self.screen.geometry()
        shot = self.screen.grabWindow(
            0,
            selection.x(),
            selection.y(),
            selection.width(),
            selection.height(),
        )
        image = shot.toImage()
        if image.isNull():
            self.cancelled.emit()
            self.close()
            return
        ATTACHMENTS.mkdir(parents=True, exist_ok=True)
        destination = ATTACHMENTS / f"{uuid.uuid4().hex}.png"
        if image.width() * image.height() > MAX_IMAGE_PIXELS:
            image = image.scaled(
                MAX_IMAGE_EDGE, MAX_IMAGE_EDGE,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        if image.save(str(destination), "PNG", 6):
            self.captured.emit(str(destination))
        else:
            self.cancelled.emit()
        self.close()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
            self.close()
            return
        super().keyPressEvent(event)
