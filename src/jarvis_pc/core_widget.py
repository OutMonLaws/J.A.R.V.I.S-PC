"""Animated visual core for the desktop interface."""

from PySide6.QtCore import QTimer
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QWidget


class CoreWidget(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(230, 230)
        self._active = False
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(40)

    @property
    def active(self) -> bool:
        return self._active

    def set_active(self, active: bool) -> None:
        self._active = active
        self.update()

    def _tick(self) -> None:
        self._phase = (self._phase + (0.045 if self._active else 0.018)) % 6.283
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height()) * 0.72
        rect_x = (self.width() - side) / 2
        rect_y = (self.height() - side) / 2
        color = QColor("#48b8ff" if self._active else "#2876bd")
        glow = QColor(color)
        glow.setAlpha(35 if self._active else 20)

        painter.setPen(QtPen := QPen(QColor(0, 0, 0, 0)))
        painter.setBrush(QBrush(glow))
        painter.drawEllipse(int(rect_x - 12), int(rect_y - 12), int(side + 24), int(side + 24))

        gradient = QLinearGradient(rect_x, rect_y, rect_x + side, rect_y + side)
        gradient.setColorAt(0.0, QColor("#b7e7ff" if self._active else "#6bb7ed"))
        gradient.setColorAt(0.48, color)
        gradient.setColorAt(1.0, QColor("#10365e"))
        painter.setPen(QPen(QColor("#9ddcff"), 2))
        painter.setBrush(QBrush(gradient))
        painter.drawEllipse(int(rect_x), int(rect_y), int(side), int(side))

        painter.setPen(QPen(QColor("#e5f7ff"), 2))
        painter.setBrush(QtBrush := QBrush(QColor(8, 30, 52, 120)))
        inset = side * 0.17
        pulse = 1.0 + (0.025 * __import__("math").sin(self._phase) if self._active else 0.0)
        inner = side * 0.52 * pulse
        painter.drawEllipse(
            int(self.width() / 2 - inner / 2),
            int(self.height() / 2 - inner / 2),
            int(inner),
            int(inner),
        )
        painter.setPen(QPen(QColor("#dff6ff"), 3))
        painter.drawPoint(self.width() // 2, self.height() // 2)
        painter.end()
