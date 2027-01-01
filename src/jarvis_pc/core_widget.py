"""Animated volumetric core for the desktop interface."""
from __future__ import annotations

import math

from PySide6.QtCore import QTimer, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget


class CoreWidget(QWidget):
    """A shaded, animated orb rendered with Qt's painter."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(180, 180)
        self._active = False
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(32)

    @property
    def active(self) -> bool:
        return self._active

    def set_active(self, active: bool) -> None:
        self._active = active
        self.update()

    def _tick(self) -> None:
        self._phase = (self._phase + (0.055 if self._active else 0.022)) % math.tau
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height()) * 0.78
        cx, cy = self.width() / 2, self.height() / 2
        pulse = 1.0 + (0.018 * math.sin(self._phase) if self._active else 0.0)
        side *= pulse
        rect = QRectF(cx - side / 2, cy - side / 2, side, side)

        glow = QRadialGradient(cx, cy, side * 0.72)
        glow.setColorAt(0.0, QColor(35, 145, 235, 55))
        glow.setColorAt(1.0, QColor(10, 35, 65, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(rect.adjusted(-side * .18, -side * .18, side * .18, side * .18))

        sphere = QRadialGradient(rect.left() + side * .34, rect.top() + side * .27, side * .82)
        sphere.setColorAt(0.0, QColor("#d8f4ff"))
        sphere.setColorAt(0.13, QColor("#72caff"))
        sphere.setColorAt(0.48, QColor("#237fca"))
        sphere.setColorAt(0.82, QColor("#10416f"))
        sphere.setColorAt(1.0, QColor("#061a32"))
        painter.setBrush(sphere)
        painter.setPen(QPen(QColor("#9cddff"), max(1.4, side * .009)))
        painter.drawEllipse(rect)

        # Curved meridians and latitude bands provide spherical depth cues.
        painter.save()
        clip = QPainterPath()
        clip.addEllipse(rect)
        painter.setClipPath(clip)
        painter.translate(cx, cy)
        painter.rotate(math.degrees(self._phase) if self._active else math.sin(self._phase) * 5)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(180, 231, 255, 115), max(1.0, side * .006)))
        for factor in (0.28, 0.55, 0.78):
            band_h = side * factor * .28
            painter.drawEllipse(QRectF(-side * .48, -band_h, side * .96, band_h * 2))
        painter.drawEllipse(QRectF(-side * .22, -side * .49, side * .44, side * .98))
        painter.drawEllipse(QRectF(-side * .43, -side * .49, side * .86, side * .98))
        painter.restore()

        highlight = QRadialGradient(rect.left() + side * .29, rect.top() + side * .22, side * .25)
        highlight.setColorAt(0.0, QColor(255, 255, 255, 170))
        highlight.setColorAt(0.35, QColor(195, 237, 255, 65))
        highlight.setColorAt(1.0, QColor(180, 230, 255, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(highlight)
        painter.drawEllipse(QRectF(rect.left() + side * .08, rect.top() + side * .06,
                                   side * .43, side * .30))
        painter.setPen(QPen(QColor("#e6f8ff"), max(1.5, side * .012)))
        painter.setBrush(QColor(5, 28, 52, 190))
        painter.drawEllipse(rect.adjusted(side * .31, side * .31, -side * .31, -side * .31))
        painter.setPen(QPen(QColor("#dff6ff"), max(2.0, side * .018)))
        painter.drawPoint(round(cx), round(cy))
        painter.end()
