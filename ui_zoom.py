"""창이 커지면 글자와 요소도 같이 키운다 (최대 1.35배)."""
import re

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QAbstractButton, QAbstractItemView

LIMIT = 16777215


def zoom_for(width: int, height: int) -> float:
    ratio = min(width / 1200, height / 760)
    return round(max(1.0, min(1.35, ratio)) * 20) / 20


def scale_css(css: str, zoom: float) -> str:
    # min/max 크기는 fit_widget 이 한 번만 키우므로 여기서는 건드리지 않는다
    def declaration(match):
        if re.match(r"\s*(min|max)-(width|height)\b", match.group(0)):
            return match.group(0)
        return re.sub(r"(\d+(?:\.\d+)?)px",
                      lambda n: n.group(0) if float(n.group(1)) <= 1 else f"{round(float(n.group(1)) * zoom)}px",
                      match.group(0))
    return re.sub(r"[\w-]+\s*:[^;{}]*", declaration, css)


def _base(widget, name: str, value):
    """코드가 새로 정한 값이면 그것을 원래 크기로 기억한다."""
    if widget.property(f"_za_{name}") != value:
        widget.setProperty(f"_zb_{name}", value)
    return widget.property(f"_zb_{name}")


def fit_widget(widget, zoom: float) -> None:
    for axis in ("Width", "Height"):
        low = getattr(widget, f"minimum{axis}")()
        high = getattr(widget, f"maximum{axis}")()
        base_low = _base(widget, f"min{axis}", low)
        base_high = _base(widget, f"max{axis}", high)
        new_low = round(base_low * zoom)
        new_high = base_high if base_high >= LIMIT else round(base_high * zoom)
        steps = [("max", new_high, high, "Maximum"), ("min", new_low, low, "Minimum")]
        if new_high < high:
            steps.reverse()
        for kind, new, old, prefix in steps:
            widget.setProperty(f"_za_{kind}{axis}", new)
            if new != old:
                getattr(widget, f"set{prefix}{axis}")(new)
    if isinstance(widget, (QAbstractButton, QAbstractItemView)):
        size = widget.iconSize()
        if size.isValid():
            base = _base(widget, "icon", size)
            new = QSize(round(base.width() * zoom), round(base.height() * zoom))
            widget.setProperty("_za_icon", new)
            if new != size:
                widget.setIconSize(new)
