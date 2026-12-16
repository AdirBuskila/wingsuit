"""Draws the 3D flyer on the graphics chip and hands it back as a picture.

It renders off screen, so the result can go into any window, including the see-through overlay.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtGui import QImage, QOffscreenSurface, QOpenGLContext, QSurfaceFormat, QVector2D, QVector3D
from PySide6.QtOpenGL import QOpenGLFramebufferObject, QOpenGLShader, QOpenGLShaderProgram, QOpenGLVertexArrayObject

SHADER = Path(__file__).with_name("flyer.glsl")
CORNERS = """#version 330 core
void main() { gl_Position = vec4(vec2((gl_VertexID << 1) & 2, gl_VertexID & 2) * 2.0 - 1.0, 0.0, 1.0); }"""


@dataclass
class Pose:
    time: float = 0.0
    zoom: float = 0.8        # half the picture's width that one wing span unit takes
    roll: float = 0.0        # radians, around the spine
    pitch: float = 0.0       # radians, nose toward or away from you
    heading: float = 0.0     # radians, clockwise from straight up
    flap: float = 0.0        # wing tips toward (+) or away from (-) you
    wind: float = 0.0        # how much the fabric flutters
    look: float = 0.0        # radians, the head turning on the neck
    glow: tuple = (1.0, 0.75, 0.4)
    cells: list = field(default_factory=lambda: [0.0] * 5)
    puff: list = field(default_factory=lambda: [0.0] * 5)
    outline: float = 1.0
    tile: bool = False       # draw the icon's sky behind it
    shift: tuple = (0.0, 0.0)


class Renderer:
    """Raises RuntimeError when this PC can't do it, so the caller can draw the simple flyer instead."""

    def __init__(self) -> None:
        fmt = QSurfaceFormat()
        fmt.setVersion(3, 3)
        fmt.setProfile(QSurfaceFormat.CoreProfile)
        self.ctx = QOpenGLContext()
        self.ctx.setFormat(fmt)
        if not self.ctx.create():
            raise RuntimeError("no OpenGL")
        if self.ctx.format().version() < (3, 3):
            raise RuntimeError("OpenGL is too old")
        self.surface = QOffscreenSurface()
        self.surface.setFormat(self.ctx.format())
        self.surface.create()
        self._current()
        self.prog = QOpenGLShaderProgram()
        if not (self.prog.addShaderFromSourceCode(QOpenGLShader.Vertex, CORNERS)
                and self.prog.addShaderFromSourceCode(QOpenGLShader.Fragment, "#version 330 core\n" + SHADER.read_text("utf-8"))
                and self.prog.link()):
            raise RuntimeError("shader: " + self.prog.log())
        self.where: dict[str, int] = {}
        self.vao = QOpenGLVertexArrayObject()
        self.vao.create()
        self.fbo: QOpenGLFramebufferObject | None = None

    def _current(self) -> None:
        if not self.ctx.makeCurrent(self.surface):
            raise RuntimeError("OpenGL context lost")

    def _set(self, name: str, value) -> None:
        if name not in self.where:
            self.where[name] = self.prog.uniformLocation(name)
        if isinstance(value, (QVector2D, QVector3D)):
            self.prog.setUniformValue(self.where[name], value)
        else:
            self.prog.setUniformValue1f(self.where[name], float(value))

    def draw(self, width: int, pose: Pose, height: int = 0) -> QImage:
        self._current()
        size = QSize(width, height or width)
        if self.fbo is None or self.fbo.size() != size:
            self.fbo = QOpenGLFramebufferObject(size)
        gl = self.ctx.functions()
        self.fbo.bind()
        gl.glViewport(0, 0, size.width(), size.height())
        gl.glDisable(0x0BE2)  # blending
        self.prog.bind()
        self.vao.bind()
        self._set("res", QVector2D(size.width(), size.height()))
        self._set("shift", QVector2D(*pose.shift))
        self._set("turn", QVector3D(pose.roll, pose.pitch, pose.heading))
        self._set("glow", QVector3D(*pose.glow))
        for name in ("time", "zoom", "flap", "wind", "look", "outline", "tile"):
            self._set(name, getattr(pose, name))
        for i in range(5):
            self._set(f"cells[{i}]", pose.cells[i])
            self._set(f"puff[{i}]", pose.puff[i])
        gl.glDrawArrays(0x0004, 0, 3)
        self.vao.release()
        self.prog.release()
        img = self.fbo.toImage()
        self.fbo.release()
        if img.isNull():
            raise RuntimeError("OpenGL gave no picture")
        return img
