"""Animated 3D-style holographic sphere for the desktop interface."""
from __future__ import annotations

import math

from PySide6.QtCore import QTimer, QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF, QRadialGradient
from PySide6.QtWidgets import QWidget


class CoreWidget(QWidget):
    """Software-rendered rotating sphere with real 3D mesh projection and lighting."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(220, 220)
        self._active = False
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(33)

    @property
    def active(self) -> bool:
        return self._active

    def set_active(self, active: bool) -> None:
        self._active = active
        self.update()

    def _tick(self) -> None:
        self._phase = (self._phase + (0.035 if self._active else 0.012)) % math.tau
        self.update()

    @staticmethod
    def _rotate(x: float, y: float, z: float, ay: float, ax: float) -> tuple[float, float, float]:
        # Y rotation followed by X tilt.
        x1 = x * math.cos(ay) + z * math.sin(ay)
        z1 = -x * math.sin(ay) + z * math.cos(ay)
        y2 = y * math.cos(ax) - z1 * math.sin(ax)
        z2 = y * math.sin(ax) + z1 * math.cos(ax)
        return x1, y2, z2

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        radius = min(self.width(), self.height()) * 0.365
        pulse = 1.0 + (0.025 * math.sin(self._phase * 2.0) if self._active else 0.0)
        radius *= pulse

        # Atmospheric halo.
        halo = QRadialGradient(cx, cy, radius * 1.65)
        halo.setColorAt(0.0, QColor(22, 151, 255, 65 if self._active else 42))
        halo.setColorAt(0.55, QColor(12, 89, 166, 25))
        halo.setColorAt(1.0, QColor(0, 20, 45, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(QPointF(cx, cy), radius * 1.65, radius * 1.65)

        # Build and depth-sort a latitude/longitude mesh. Each triangle is
        # independently lit, producing a genuinely volumetric shaded surface.
        longitude_steps, latitude_steps = 64, 32
        ay = self._phase if self._active else self._phase * 0.42
        ax = -0.28 + math.sin(self._phase * 0.45) * 0.07
        vertices: list[list[tuple[float, float, float]]] = []
        for j in range(latitude_steps + 1):
            lat = -math.pi / 2 + math.pi * j / latitude_steps
            ring = []
            for i in range(longitude_steps + 1):
                lon = math.tau * i / longitude_steps
                p = self._rotate(math.cos(lat) * math.cos(lon),
                                 math.sin(lat),
                                 math.cos(lat) * math.sin(lon), ay, ax)
                ring.append(p)
            vertices.append(ring)

        light = (-0.42, -0.55, 0.72)
        triangles = []
        for j in range(latitude_steps):
            for i in range(longitude_steps):
                quad = (vertices[j][i], vertices[j][i + 1],
                        vertices[j + 1][i + 1], vertices[j + 1][i])
                for a, b, c in ((quad[0], quad[1], quad[2]), (quad[0], quad[2], quad[3])):
                    if (a[0] + b[0] + c[0]) / 3.0 < -1.0:
                        continue
                    zavg = (a[2] + b[2] + c[2]) / 3.0
                    nx, ny, nz = ((a[0] + b[0] + c[0]) / 3.0,
                                  (a[1] + b[1] + c[1]) / 3.0,
                                  (a[2] + b[2] + c[2]) / 3.0)
                    diffuse = max(0.0, nx * light[0] + ny * light[1] + nz * light[2])
                    intensity = 0.20 + diffuse * 0.78
                    spec = max(0.0, (nx * -0.48 + ny * -0.58 + nz * 0.66)) ** 18
                    triangles.append((zavg, a, b, c, intensity, spec))

        for _, a, b, c, intensity, spec in sorted(triangles, key=lambda item: item[0]):
            points = [QPointF(cx + p[0] * radius, cy - p[1] * radius) for p in (a, b, c)]
            blue = min(255, int(75 + 145 * intensity + 35 * spec))
            green = min(255, int(35 + 125 * intensity + 90 * spec))
            red = min(255, int(8 + 30 * intensity + 85 * spec))
            painter.setPen(QPen(QColor(48, 177, 245, 38), 0.45))
            painter.setBrush(QColor(red, green, blue, 245))
            painter.drawPolygon(QPolygonF(points))

        # Fine holographic longitude and latitude curves, clipped to the globe.
        painter.save()
        painter.setClipPath(self._sphere_clip(cx, cy, radius))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(130, 224, 255, 90 if self._active else 58), 0.8))
        for meridian in (-1.0, -0.62, 0.0, 0.62, 1.0):
            path = []
            for k in range(65):
                lat = -math.pi / 2 + math.pi * k / 64
                lon = meridian * math.pi / 2
                x, y, z = self._rotate(math.cos(lat) * math.cos(lon),
                                       math.sin(lat),
                                       math.cos(lat) * math.sin(lon), ay, ax)
                if z >= -0.04:
                    path.append(QPointF(cx + x * radius, cy - y * radius))
            if len(path) > 1:
                from PySide6.QtGui import QPainterPath
                curve = QPainterPath(path[0])
                for point in path[1:]:
                    curve.lineTo(point)
                painter.drawPath(curve)
        painter.restore()

        # Crisp atmospheric rim and small central energy nucleus.
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(104, 210, 255, 190), 1.5))
        painter.drawEllipse(QPointF(cx, cy), radius, radius)
        nucleus = QRadialGradient(cx - radius * 0.12, cy - radius * 0.16, radius * 0.28)
        nucleus.setColorAt(0.0, QColor(235, 252, 255, 245))
        nucleus.setColorAt(0.22, QColor(82, 205, 255, 220))
        nucleus.setColorAt(1.0, QColor(15, 103, 180, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(nucleus)
        painter.drawEllipse(QPointF(cx, cy), radius * 0.24, radius * 0.24)
        painter.end()

    @staticmethod
    def _sphere_clip(cx: float, cy: float, radius: float):
        from PySide6.QtGui import QPainterPath
        path = QPainterPath()
        path.addEllipse(QPointF(cx, cy), radius, radius)
        return path
