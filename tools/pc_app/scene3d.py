"""Enkel 3D-visning av kortet (ren QPainter, ingen OpenGL nødvendig).

Tegner kortet som en tynn boks med noen komponent-klosser, orientert etter estimatet. Dra med musen for å rotere
kameraet, bruk musehjulet for å zoome. Piler: kortets X (rød), Y (grønn), Z (blå); tyngdekraft (grå);
fart (oransje, i verdensrammen); rotasjonsakse (lilla).

Mål og komponentplassering er en grov skisse og kan justeres i BOARD_* under.
Kroppsaksene er sensorens (BMI270) X/Y/Z. Hvis sensoren ikke ligger parallelt med kortkantene, endre AXIS_MAP.
"""
from __future__ import annotations

import math
import random
import time
from collections import deque

import numpy as np
from PySide6 import QtCore, QtGui, QtOpenGLWidgets, QtWidgets

from .environments import ENVIRONMENTS
from .gl_renderer_envs import GL_ENVS
from .estimator import quat_to_R
from .models3d import LED2_POS, MODEL_BUILDERS, TOP_Z, get_model

# Sensor -> kropp. Identitet = sensorens akser er parallelle med modellens (X fremover/langs kortet).
AXIS_MAP = np.eye(3)

# Spor og tekst på kortets overside (kortkoordinater i mm), tegnes flatt på kortet
TRACES = [
    [(-4, -3), (-4, -9), (-10, -9.5)], [(-4, 0), (3, 0), (3, 6)], [(0, -3), (8, -3), (8, -11)], [(0, -1), (10.5, -1), (10.5, -11)],
    [(-7, -3), (-14, -3), (-14, -8)], [(-7, 0), (-14, 0), (-14, 8)], [(-2, 0.5), (-2, 11.5)], [(2, 1), (2, 6)],
    [(4, -3), (13, -3), (13, -11)], [(-4, 0.5), (-9, 6), (-9, 11.5)], [(5, 0), (5, 11.5)], [(1, 0), (17, 0)],
]
HOLES = [(-23.0, 12.5), (23.0, 12.5), (-23.0, -12.5), (23.0, -12.5)]

MAX_EXTRAPOLATION_S = 0.04     # lengste tid vi gjetter frem i tid (hvis data uteblir, fryser modellen heller)
PIPELINE_LEAD_S = 0.004        # typisk forsinkelse USB + parsing som ikke er synlig på PC-klokka
ARROW_KINDS = (("axes", "Kroppsakser (X, Y, Z)"), ("gravity", "Tyngdekraft"), ("velocity", "Fart"),
               ("rotation", "Rotasjonsakse"))


def _rodrigues(omega_rad: np.ndarray) -> np.ndarray:
    """Rotasjonsmatrise for en liten rotasjonsvektor."""
    th = float(np.linalg.norm(omega_rad))
    if th < 1e-9:
        return np.eye(3)
    k = omega_rad / th
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + math.sin(th) * K + (1 - math.cos(th)) * (K @ K)


def _hull(points: np.ndarray) -> np.ndarray:
    """Konveks innhylling (monotone chain) av 2D-punkter."""
    pts = sorted(map(tuple, points))
    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for q in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], q) <= 0:
            lower.pop()
        lower.append(q)
    for q in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], q) <= 0:
            upper.pop()
        upper.append(q)
    return np.array(lower[:-1] + upper[:-1])


class SceneBase:
    """All logikk for 3D-scenen. Blandes inn i en Qt-widget: Scene3D (QPainter, CPU) eller GLScene3D (OpenGL, GPU)."""

    HI_DETAIL = False
    IS_GL = False
    ENV_NAMES = list(ENVIRONMENTS)
    STATE = ("azimuth", "elevation", "zoom", "R0", "omega_body", "t_state", "axis_world", "rate_dps", "vel_world",
             "arrows", "flame_level", "show_trail", "auto_orbit", "sd_logging", "hud", "_trail", "_trail_t",
             "_model_name", "_env_name", "clean")

    def __init__(self) -> None:
        super().__init__()
        self._model_name, self._env_name = "Kretskort", self.ENV_NAMES[0] if self.IS_GL else "Studio"
        self.setMinimumSize(380, 300)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.azimuth = math.radians(-50)
        self.elevation = math.radians(25)
        self.zoom = 4.0                      # piksler per mm
        self._drag = None
        self.R0 = np.eye(3)                  # kropp -> verden ved siste estimat
        self.omega_body = np.zeros(3)        # rad/s, brukes til å gjette frem til tegnetidspunktet
        self.t_state = time.monotonic()      # når estimatet ble til (ankomst på PC)
        self.axis_world = np.array([0.0, 0.0, 1.0])
        self.rate_dps = 0.0
        self.vel_world = np.zeros(3)
        self.model = get_model("Kretskort", self.HI_DETAIL)
        self.env = None if self.IS_GL else ENVIRONMENTS["Studio"]
        self.scale = self.model.radius / 29.2        # skalerer piler, rutenett m.m. etter modellstørrelse
        self.ground_z = -0.85 * self.model.radius
        self.arrows = {k: True for k, _ in ARROW_KINDS}
        self.flame_level = 0.0
        self.show_trail = True
        self.clean = False
        self.auto_orbit = False
        self.sd_logging = False              # LED2 blinker som på kortet
        self.hud = None                      # settes av cockpit-visningen
        self._trail: deque = deque(maxlen=150)
        self._trail_t = 0.0
        self._last_paint = time.monotonic()

    # --- Valg ---
    def set_model(self, name: str, reset_zoom: bool = True) -> None:
        self._model_name = name
        self.model = get_model(name, self.HI_DETAIL)
        self.scale = self.model.radius / 29.2
        self.ground_z = -0.85 * self.model.radius
        self._trail.clear()
        if reset_zoom:
            self.zoom = self.model.zoom_hint * 1.55
        self.update()

    def set_env(self, name: str) -> None:
        if name not in self.ENV_NAMES:
            name = self.ENV_NAMES[0]
        self._env_name = name
        if not self.IS_GL:
            self.env = ENVIRONMENTS[name]
        self.update()

    def set_arrow(self, kind: str, on: bool) -> None:
        self.arrows[kind] = on
        self.update()

    # --- Tilstand inn ---
    def set_state(self, quat, axis_world, rate_dps: float, vel_world, omega_dps=None, t_rx: float | None = None) -> None:
        """t_rx: monotonic-tid da estimatet ble beregnet. Med omega_dps gjettes orienteringen frem til tegnetidspunktet,
        slik at modellen følger kortet uten merkbar etterslep selv om data kommer i rykk."""
        self.R0 = quat_to_R(np.asarray(quat, float))
        self.omega_body = np.zeros(3) if omega_dps is None else np.radians(np.asarray(omega_dps, float))
        self.t_state = time.monotonic() if t_rx is None else t_rx
        self.axis_world = np.asarray(axis_world, float)
        self.rate_dps = float(rate_dps)
        self.vel_world = np.asarray(vel_world, float)
        self.update()

    def _current_R(self) -> np.ndarray:
        dt = min(MAX_EXTRAPOLATION_S, max(0.0, time.monotonic() - self.t_state + PIPELINE_LEAD_S))
        if dt <= 0 or not self.omega_body.any():
            return self.R0
        return self.R0 @ _rodrigues(self.omega_body * dt)

    # --- Kamera ---
    def _basis(self):
        f = -np.array([math.cos(self.elevation) * math.cos(self.azimuth),
                       math.cos(self.elevation) * math.sin(self.azimuth), math.sin(self.elevation)])
        right = np.cross(f, [0, 0, 1.0])
        right /= np.linalg.norm(right)
        up = np.cross(right, f)
        return f, right, up

    def _proj(self, pts, right, up):
        """Projiser (...,3) til skjermkoordinater (x, y)."""
        cx, cy = self.width() / 2, self.height() / 2 + 10
        return cx + self.zoom * (pts @ right), cy - self.zoom * (pts @ up)

    def _project(self, p, right, up, f):
        x, y = self._proj(np.asarray(p, float), right, up)
        return QtCore.QPointF(float(x), float(y)), float(p @ f)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        self._drag = e.position()
        self.setFocus()

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        if self._drag is None:
            return
        d = e.position() - self._drag
        self._drag = e.position()
        self.azimuth -= d.x() * 0.01
        self.elevation = max(math.radians(-85), min(math.radians(85), self.elevation + d.y() * 0.01))
        self.update()

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        self._drag = None

    def wheelEvent(self, e) -> None:  # noqa: N802
        self.zoom = max(1.0, min(30.0, self.zoom * (1.1 if e.angleDelta().y() > 0 else 1 / 1.1)))
        self.update()

    def keyPressEvent(self, e) -> None:  # noqa: N802
        k = e.key()
        if k == QtCore.Qt.Key_A:
            self.auto_orbit = not self.auto_orbit
        elif k == QtCore.Qt.Key_T:
            self.show_trail = not self.show_trail
            self._trail.clear()
        elif k == QtCore.Qt.Key_V:
            on = not any(self.arrows.values())
            for kind in self.arrows:
                self.arrows[kind] = on
        elif k == QtCore.Qt.Key_R:
            self.azimuth, self.elevation, self.zoom = math.radians(-50), math.radians(25), self.model.zoom_hint
        elif k == QtCore.Qt.Key_1:
            self.azimuth, self.elevation = math.radians(-50), math.radians(25)
        elif k == QtCore.Qt.Key_2:
            self.azimuth, self.elevation = math.radians(-90), math.radians(85)   # ovenfra
        elif k == QtCore.Qt.Key_3:
            self.azimuth, self.elevation = math.radians(-90), math.radians(0)    # fra siden
        else:
            super().keyPressEvent(e)
            return
        self.update()

    # --- Tegning ---
    def draw_shadow(self, p, R, right, up) -> None:
        w = self.model.hull_pts @ R.T
        hull = _hull(w[:, :2])
        if len(hull) < 3:
            return
        pts = np.column_stack([hull, np.full(len(hull), self.ground_z)])
        sx, sy = self._proj(pts, right, up)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(0, 0, 0, 110))
        p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(float(a), float(b)) for a, b in zip(sx, sy)]))

    def _draw_trail(self, p, R, right, up) -> None:
        now = time.monotonic()
        if now - self._trail_t > 0.008:             # ca. 120 punkter/s
            self._trail.append(R @ np.array([38.0 * self.scale, 0.0, 0.0]))
            self._trail_t = now
        n = len(self._trail)
        if n < 2:
            return
        pts = np.array(self._trail)
        sx, sy = self._proj(pts, right, up)
        for k in range(1, n):
            a = int(200 * (k / n) ** 1.5)
            p.setPen(QtGui.QPen(QtGui.QColor(76, 201, 240, a), 2.0))
            p.drawLine(QtCore.QPointF(sx[k - 1], sy[k - 1]), QtCore.QPointF(sx[k], sy[k]))

    def _board_transform(self, R, right, up, z: float) -> QtGui.QTransform:
        """Affin avbildning fra kortkoordinater (mm) til skjerm. (Ortografisk projeksjon er affin, så dekor blir eksakt.)"""
        o = R @ np.array([0.0, 0.0, z])
        ex, ey = R @ np.array([1.0, 0.0, 0.0]), R @ np.array([0.0, 1.0, 0.0])
        ox, oy = self._proj(o, right, up)
        z_ = self.zoom
        return QtGui.QTransform(z_ * float(ex @ right), -z_ * float(ex @ up), z_ * float(ey @ right), -z_ * float(ey @ up),
                                float(ox), float(oy))

    def _draw_decals(self, p, R, right, up) -> None:
        p.save()
        p.setTransform(self._board_transform(R, right, up, TOP_Z + 0.01), True)
        p.setPen(QtGui.QPen(QtGui.QColor(120, 220, 140, 120), 0.45, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin))
        for line in TRACES:
            p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in line]))
        p.setPen(QtGui.QPen(QtGui.QColor(15, 40, 20), 0.2))
        p.setBrush(QtGui.QColor(12, 18, 14))
        for x, y in HOLES:
            p.drawEllipse(QtCore.QPointF(x, y), 1.3, 1.3)
        p.scale(0.1, -0.1)                              # tekst oppå kortet: y opp i kortkoordinater, så snu y
        f = QtGui.QFont("Consolas")
        f.setPixelSize(30)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QtGui.QColor(235, 240, 235, 210))
        p.drawText(QtCore.QPointF(-110, -65), "USB_PCB")
        f.setPixelSize(14)
        f.setBold(False)
        p.setFont(f)
        p.drawText(QtCore.QPointF(-110, -45), "STM32G431")
        p.restore()

    def _draw_led_glow(self, p, R, right, up) -> None:
        if not self.sd_logging or int(time.monotonic() * 4) % 2:        # blinker 2 Hz som USR_LED2
            return
        c = R @ np.array(LED2_POS)
        x, y = self._proj(c, right, up)
        g = QtGui.QRadialGradient(QtCore.QPointF(float(x), float(y)), 20)
        g.setColorAt(0, QtGui.QColor(90, 255, 130, 200))
        g.setColorAt(1, QtGui.QColor(90, 255, 130, 0))
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(g)
        p.drawEllipse(QtCore.QPointF(float(x), float(y)), 20, 20)

    def _render(self, p) -> None:
        now = time.monotonic()
        if self.auto_orbit:
            self.azimuth += 0.35 * (now - self._last_paint)
        self._last_paint = now
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        f, right, up = self._basis()
        R = self._current_R()
        if self.IS_GL:
            self._draw_gl_scene(p, R, f, right, up)
        else:
            self.env.draw(self, p, f, right, up, R)
        if self.show_trail:
            self._draw_trail(p, R, right, up)

        m = self.model
        if not self.IS_GL:
            self._draw_model(p, R, f, right, up)
            if m.top_face is not None:
                self._draw_led_glow(p, R, right, up)
            if m.flame is not None:
                self._draw_flame(p, R, right, up)

        self._draw_arrows(p, right, up, f, R)
        if self.hud is not None:
            from .hud import draw_hud
            draw_hud(p, self.width(), self.height(), self.hud)
        elif not getattr(self, "clean", False):
            p.setPen(QtGui.QColor("#8b949e"))
            p.drawText(10, 18, "Dra for å rotere kameraet, hjul for zoom")

    def _draw_model(self, p, R, f, right, up) -> None:
        # Alle flater på en gang: roter, kast de som vender bort, sorter bakfra og frem, skygg
        m = self.model
        wc = m.corners @ R.T                           # (F,4,3)
        wn = m.normals @ R.T                           # (F,3)
        visible = np.nonzero(wn @ f <= 0)[0]
        depth = wc[visible].mean(axis=1) @ f
        order = visible[np.argsort(-depth)]
        sx, sy = self._proj(wc[order], right, up)      # (V,4)
        shade = 0.42 + 0.58 * np.maximum(0.0, wn[order] @ self.env.light)
        rgb = np.clip(m.colors[order] * shade[:, None], 0, 255).astype(int)
        smooth_edges = m.top_face is None              # runde former (sylindre) ser best ut uten mørke kanter
        p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 110), 1))
        for k in range(len(order)):
            poly = QtGui.QPolygonF([QtCore.QPointF(sx[k, j], sy[k, j]) for j in range(4)])
            fill = QtGui.QColor(int(rgb[k, 0]), int(rgb[k, 1]), int(rgb[k, 2]))
            if smooth_edges:
                p.setPen(QtGui.QPen(fill, 1))          # kantlinje i flatens egen farge: ingen sømmer mellom flatene
            p.setBrush(fill)
            p.drawPolygon(poly)
            if m.top_face is not None and order[k] == m.top_face:   # dekor ligger på kortets overside
                self._draw_decals(p, R, right, up)

    def _draw_flame(self, p, R, right, up) -> None:
        """Rakettflamme bak dysen. Størrelsen følger lineær akselerasjon, med litt flimmer."""
        lvl = self.flame_level
        if lvl < 0.03:
            return
        nozzle, direction, length, radius = self.model.flame
        flick = 0.85 + 0.15 * math.sin(time.monotonic() * 47) * math.sin(time.monotonic() * 31)
        L = length * lvl * flick
        n0 = np.array(nozzle, float)
        d = np.array(direction, float)
        side = np.array([0.0, 1.0, 0.0])
        top = np.array([0.0, 0.0, 1.0])
        for scale, col in ((1.0, QtGui.QColor(255, 120, 30, 150)), (0.55, QtGui.QColor(255, 220, 120, 210)), (0.25, QtGui.QColor(255, 255, 240, 240))):
            r = radius * scale * (0.5 + 0.5 * lvl)
            pts = [n0 + side * r, n0 + d * L * scale, n0 - side * r, n0 + top * r, n0 + d * L * scale, n0 - top * r]
            for tri in (pts[:3], pts[3:]):
                sx, sy = self._proj(np.array([R @ q for q in tri]), right, up)
                p.setPen(QtCore.Qt.NoPen)
                p.setBrush(col)
                p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(float(a), float(b)) for a, b in zip(sx, sy)]))

    def _arrow(self, p, start, end, color, right, up, f, width=2.0, label="") -> None:
        a, _ = self._project(start, right, up, f)
        b, _ = self._project(end, right, up, f)
        pen = QtGui.QPen(QtGui.QColor(color), width)
        p.setPen(pen)
        p.drawLine(a, b)
        d = b - a
        n = math.hypot(d.x(), d.y())
        if n > 6:
            ux, uy = d.x() / n, d.y() / n
            head = QtGui.QPolygonF([b, QtCore.QPointF(b.x() - 8 * ux + 4 * uy, b.y() - 8 * uy - 4 * ux),
                                    QtCore.QPointF(b.x() - 8 * ux - 4 * uy, b.y() - 8 * uy + 4 * ux)])
            p.setBrush(QtGui.QColor(color))
            p.drawPolygon(head)
        if label:
            p.drawText(b + QtCore.QPointF(4, -4), label)

    def _draw_arrows(self, p, right, up, f, R) -> None:
        origin = np.zeros(3)
        k = self.scale
        arr = self.arrows
        if arr["axes"]:                                # modellens egne akser (følger modellen)
            for i, (color, name) in enumerate((("#ff5c5c", "X"), ("#4cd964", "Y"), ("#5aa9ff", "Z"))):
                axis = np.zeros(3)
                axis[i] = 1.0
                self._arrow(p, origin, R @ (AXIS_MAP @ axis) * 38 * k, color, right, up, f, 2.5, name)
        if arr["gravity"]:
            self._arrow(p, np.zeros(3), np.array([0, 0, -34.0 * k]), "#8b949e", right, up, f, 1.5, "g")
        speed = float(np.linalg.norm(self.vel_world))
        if arr["velocity"] and speed > 0.02:           # 1 m/s = 60 mm (skalert)
            self._arrow(p, origin, self.vel_world * 60.0 * k, "#ffa657", right, up, f, 3.0, f"{speed:.2f} m/s")
        if arr["rotation"] and self.rate_dps > 3.0:
            ax = self.axis_world * 45.0 * k
            self._arrow(p, -ax, ax, "#d2a8ff", right, up, f, 2.0, f"{self.rate_dps:.0f}°/s")


class Scene3D(SceneBase, QtWidgets.QWidget):
    """CPU-tegning med QPainter (fungerer overalt)."""

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QtGui.QPainter(self)
        self._render(p)
        p.end()


class GLScene3D(SceneBase, QtOpenGLWidgets.QOpenGLWidget):
    """GPU-tegning: modellen tegnes med OpenGL (moderngl); bakgrunn, piler og HUD med QPainter oppå."""

    HI_DETAIL = True
    IS_GL = True
    ENV_NAMES = list(GL_ENVS)
    failed = QtCore.Signal(str)

    def __init__(self) -> None:
        super().__init__()
        fmt = QtGui.QSurfaceFormat()
        fmt.setProfile(QtGui.QSurfaceFormat.CompatibilityProfile)
        fmt.setDepthBufferSize(24)
        fmt.setSamples(0)
        fmt.setSwapInterval(1)
        self.setFormat(fmt)
        self._gl = None
        self._dead = False

    def initializeGL(self) -> None:  # noqa: N802
        try:
            import moderngl
            from .gl_renderer import GLSceneRenderer
            ctx = moderngl.create_context()
            self._gl = GLSceneRenderer(ctx)
            self.gl_info = ctx.info.get("GL_RENDERER", "?")
        except Exception as exc:  # noqa: BLE001
            self._dead = True
            msg = f"{type(exc).__name__}: {exc}"
            QtCore.QTimer.singleShot(0, lambda m=msg: self.failed.emit(m))

    def paintGL(self) -> None:  # noqa: N802
        p = QtGui.QPainter(self)
        if self._dead:
            p.fillRect(self.rect(), QtGui.QColor("#0d1117"))
            p.end()
            return
        try:
            self._render(p)
        except Exception as exc:  # noqa: BLE001
            self._dead = True
            msg = f"{type(exc).__name__}: {exc}"
            QtCore.QTimer.singleShot(0, lambda m=msg: self.failed.emit(m))
        p.end()

    def _proj(self, pts, right, up):
        """Perspektiv, samme som GLSL projectW i gl_renderer."""
        from .gl_renderer import PERSP_DIST_R
        D = PERSP_DIST_R * self.model.radius
        f, _, _ = self._basis()
        zd = np.asarray(pts) @ f + D
        s = D / zd
        cx, cy = self.width() / 2, self.height() / 2 + 10
        return cx + self.zoom * (pts @ right) * s, cy - self.zoom * (pts @ up) * s

    def _draw_gl_scene(self, p, R, f, right, up) -> None:
        if self._gl is None:
            return
        dpr = self.devicePixelRatioF()
        p.beginNativePainting()
        try:
            self._gl.draw_frame(self.defaultFramebufferObject(), (int(self.width() * dpr), int(self.height() * dpr)),
                                (self.width(), self.height()), self.model, R, f, right, up, self.zoom, self._env_name,
                                self.flame_level, self.ground_z)
        finally:
            p.endNativePainting()


_OWN = {"_scene", "_lay", "_cpu_only", "_info", "gpu_changed", "_pending"}


class SceneHost(QtWidgets.QWidget):
    """Beholder som viser enten GPU- eller CPU-scenen og sender alle scene-kall videre til den aktive. Faller automatisk
    tilbake til CPU hvis OpenGL ikke kan startes."""

    gpu_changed = QtCore.Signal(bool)

    def __init__(self) -> None:
        super().__init__()
        self.__dict__["_scene"] = None
        self.setMinimumSize(380, 300)
        self._lay = QtWidgets.QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._info = ""
        import os
        want = os.environ.get("USB_PCB_RENDERER", "").lower()
        platform = QtGui.QGuiApplication.platformName()
        try:
            import moderngl  # noqa: F401
            have_gl = platform not in ("offscreen", "minimal")
        except ImportError:
            have_gl = False
        self._cpu_only = want == "cpu"
        self.set_gpu(have_gl and not self._cpu_only and want != "cpu")

    @property
    def is_gpu(self) -> bool:
        return isinstance(self._scene, GLScene3D)

    def set_gpu(self, on: bool) -> None:
        old = self._scene
        new = GLScene3D() if on else Scene3D()
        if old is not None:
            for k in SceneBase.STATE:
                if hasattr(old, k):
                    setattr(new, k, getattr(old, k))
            new.set_model(old._model_name, reset_zoom=False)
            new.set_env(old._env_name)
            new.setParent(None)
            self._lay.removeWidget(old)
            old.hide()
            old.deleteLater()
        if old is None and on:
            new.elevation = math.radians(22)
            new.zoom = new.model.zoom_hint * 1.55
        self._lay.addWidget(new)
        self.__dict__["_scene"] = new
        if on:
            new.failed.connect(self._gl_failed)
        self.setFocusProxy(new)
        self.gpu_changed.emit(on)

    def _gl_failed(self, msg: str) -> None:
        self._info = msg
        print(f"OpenGL feilet, bruker CPU-tegning: {msg}")
        self._cpu_only = True
        self.set_gpu(False)

    def __getattr__(self, name):
        sc = self.__dict__.get("_scene")
        if sc is None:
            raise AttributeError(name)
        return getattr(sc, name)

    def __setattr__(self, name, value) -> None:
        sc = self.__dict__.get("_scene")
        if sc is None or name in _OWN or name.startswith("_q") or name in ("_scene",):
            self.__dict__[name] = value
        elif hasattr(sc, name) and not hasattr(QtWidgets.QWidget, name):
            setattr(sc, name, value)
        else:
            self.__dict__[name] = value


class SceneControls(QtWidgets.QWidget):
    """Verktøylinje over 3D-visningen: modell, omgivelser, vektorpiler, spor og auto-rotering."""

    def __init__(self, scene) -> None:
        super().__init__()
        self.scene = scene
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.model_box = QtWidgets.QComboBox()
        self.model_box.addItems(list(MODEL_BUILDERS))
        self.env_box = QtWidgets.QComboBox()
        self.env_box.addItems(scene.ENV_NAMES)
        self.arrow_btn = QtWidgets.QToolButton()
        self.arrow_btn.setText("Vektorpiler")
        self.arrow_btn.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        menu = QtWidgets.QMenu(self.arrow_btn)
        self._arrow_actions = {}
        for kind, label in ARROW_KINDS:
            act = menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(True)
            act.toggled.connect(lambda on, k=kind: scene.set_arrow(k, on))
            self._arrow_actions[kind] = act
        menu.addSeparator()
        menu.addAction("Alle av/på (V)").triggered.connect(self.toggle_all_arrows)
        self.arrow_btn.setMenu(menu)
        self.trail_box = QtWidgets.QCheckBox("Spor")
        self.trail_box.setChecked(True)
        self.orbit_box = QtWidgets.QCheckBox("Auto-rotér")
        self.gpu_box = QtWidgets.QCheckBox("GPU")
        self.gpu_box.setToolTip("Tegn modellen med OpenGL (per-piksel-lys, mer detaljer). Av = CPU-tegning.")
        self.gpu_box.setChecked(scene.is_gpu)
        self.gpu_box.setEnabled(not scene._cpu_only or scene.is_gpu)
        self.gpu_box.toggled.connect(scene.set_gpu)
        scene.gpu_changed.connect(self._gpu_changed)
        for w in (QtWidgets.QLabel("Modell:"), self.model_box, QtWidgets.QLabel("Omgivelser:"), self.env_box,
                  self.arrow_btn, self.trail_box, self.orbit_box, self.gpu_box):
            lay.addWidget(w)
        lay.addStretch(1)
        self.model_box.currentTextChanged.connect(lambda n: scene.set_model(n))
        self.env_box.currentTextChanged.connect(scene.set_env)
        self.trail_box.toggled.connect(self._set_trail)
        self.orbit_box.toggled.connect(self._set_orbit)

    def _fill_envs(self) -> None:
        self.env_box.blockSignals(True)
        self.env_box.clear()
        self.env_box.addItems(self.scene.ENV_NAMES)
        self.env_box.setCurrentText(self.scene._env_name)
        self.env_box.blockSignals(False)

    def _gpu_changed(self, on: bool) -> None:
        self._fill_envs()
        self.gpu_box.blockSignals(True)
        self.gpu_box.setChecked(on)
        self.gpu_box.blockSignals(False)
        sc = self.scene
        sc.set_arrow  # (tilstand er allerede kopiert til den nye scenen)
        for kind, act in self._arrow_actions.items():
            act.blockSignals(True)
            act.setChecked(sc.arrows[kind])
            act.blockSignals(False)

    def toggle_all_arrows(self) -> None:
        on = not any(a.isChecked() for a in self._arrow_actions.values())
        for a in self._arrow_actions.values():
            a.setChecked(on)

    def _set_trail(self, on: bool) -> None:
        self.scene.show_trail = on
        self.scene._trail.clear()

    def _set_orbit(self, on: bool) -> None:
        self.scene.auto_orbit = on
        self.scene.update()
