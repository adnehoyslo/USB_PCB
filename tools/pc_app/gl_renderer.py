"""GPU-tegning av modellene (OpenGL 3.3 via moderngl): per-piksel-lys, glatte normaler, blankhet, kantutjevning og teksturer.

Brukes som «innfelt» i Qt: scenen tegner bakgrunn, spor, piler og HUD med QPainter, og denne klassen tegner selve
modellen mellom beginNativePainting/endNativePainting. Projeksjonen er den samme ortografiske som i CPU-tegningen
(skjerm = senter + zoom·(p·høyre, p·opp)), så piler og dekor havner nøyaktig oppå modellen.
"""
from __future__ import annotations

import moderngl
from PySide6 import QtGui
import numpy as np

VERT = """
#version 330
in vec3 in_pos;
in vec3 in_nrm;
in vec3 in_col;
in vec2 in_uv;
in float in_spec;
uniform mat3 uR;
uniform vec3 uRight;
uniform vec3 uUp;
uniform vec3 uF;
uniform float uZoom;
uniform float uDepth;
uniform vec2 uSize;
out vec3 v_n;
out vec3 v_col;
out vec2 v_uv;
out float v_spec;
void main() {
    vec3 w = uR * in_pos;
    v_n = uR * in_nrm;
    v_col = in_col;
    v_uv = in_uv;
    v_spec = in_spec;
    gl_Position = vec4(dot(w, uRight) * uZoom / (uSize.x * 0.5),
                       (dot(w, uUp) * uZoom - 10.0) / (uSize.y * 0.5),
                       dot(w, uF) / uDepth, 1.0);
}
"""

FRAG = """
#version 330
in vec3 v_n;
in vec3 v_col;
in vec2 v_uv;
in float v_spec;
uniform vec3 uF;
uniform vec3 uLight;
uniform vec3 uLightCol;
uniform vec3 uSky;
uniform vec3 uGround;
uniform vec3 uRim;
uniform sampler2D uTex;
out vec4 fragColor;
void main() {
    vec3 n = normalize(v_n);
    vec3 V = -uF;                                   // mot kamera (ortografisk: konstant)
    if (dot(n, V) < 0.0) n = -n;                    // tosidig: flater kan ha vilkårlig omløpsretning
    vec3 base = v_col * texture(uTex, v_uv).rgb;
    float ndl = max(dot(n, uLight), 0.0);
    vec3 amb = mix(uGround, uSky, 0.5 + 0.5 * n.z) * 0.6;
    vec3 fill = vec3(0.16) * max(dot(n, normalize(vec3(-uLight.xy, 0.25))), 0.0);
    vec3 H = normalize(uLight + V);
    float gloss = 12.0 + 140.0 * v_spec;
    float sp = pow(max(dot(n, H), 0.0), gloss) * (0.15 + 0.85 * v_spec);
    float fres = pow(1.0 - max(dot(n, V), 0.0), 3.0);
    vec3 col = base * (amb + uLightCol * ndl * 0.95 + fill)
             + uLightCol * sp * (0.35 + 0.65 * v_spec)
             + uRim * fres * (0.10 + 0.35 * v_spec);
    fragColor = vec4(min(col, vec3(1.0)), 1.0);
}
"""


class _Safe:
    """Uniform-oppslag som ignorerer uniformer kompilatoren har fjernet."""

    class _Null:
        value = None

        def write(self, _b) -> None:
            pass

    def __init__(self, prog) -> None:
        self.prog = prog

    def __getitem__(self, k):
        return self.prog[k] if k in self.prog else self._Null()


class GLModelRenderer:
    def __init__(self, ctx: moderngl.Context) -> None:
        self.ctx = ctx
        self.prog = ctx.program(vertex_shader=VERT, fragment_shader=FRAG)
        self._cache: dict[int, tuple] = {}
        white = ctx.texture((1, 1), 3, bytes([255, 255, 255]))
        self._white = white
        self._restore_qt_state()

    @staticmethod
    def _restore_qt_state() -> None:
        """Rydd opp etter moderngl så Qts egen tegning (QPainter) fortsetter fra en kjent tilstand: moderngl setter
        GL_UNPACK_ALIGNMENT=1 (Qt antar 4, ellers blir tekst stripete) og lar program/VAO/buffere/tekstur stå bundet."""
        qctx = QtGui.QOpenGLContext.currentContext()
        if qctx is None:
            return
        fn = qctx.extraFunctions()
        fn.glPixelStorei(0x0CF5, 4)              # GL_UNPACK_ALIGNMENT
        fn.glUseProgram(0)
        fn.glBindVertexArray(0)
        fn.glBindBuffer(0x8892, 0)               # GL_ARRAY_BUFFER
        fn.glBindBuffer(0x8893, 0)               # GL_ELEMENT_ARRAY_BUFFER
        fn.glActiveTexture(0x84C0)               # GL_TEXTURE0
        fn.glBindTexture(0x0DE1, 0)              # GL_TEXTURE_2D
        fn.glDisable(0x0B71)                     # GL_DEPTH_TEST
        fn.glDisable(0x0B44)                     # GL_CULL_FACE
        fn.glDepthMask(1)

    def _upload(self, model):
        key = id(model)
        if key in self._cache:
            return self._cache[key]
        c = model.corners                                  # (F,4,3)
        vn = model.vnormals if model.vnormals is not None else np.repeat(model.normals[:, None, :], 4, axis=1)
        uv = model.uv if model.uv is not None else np.zeros((len(c), 4, 2))
        spec = model.spec if model.spec is not None else np.full(len(c), 0.25)
        col = model.colors / 255.0
        verts = []
        for fi in range(len(c)):
            q = c[fi]
            tris = [(0, 1, 2)]
            if not (np.allclose(q[2], q[3]) or np.allclose(q[3], q[0])):
                tris.append((0, 2, 3))
            for t in tris:
                for k in t:
                    verts.append([*q[k], *vn[fi, k], *col[fi], *uv[fi, k], spec[fi]])
        data = np.asarray(verts, dtype="f4")
        vbo = self.ctx.buffer(data.tobytes())
        vao = self.ctx.vertex_array(self.prog, [(vbo, "3f 3f 3f 2f 1f", "in_pos", "in_nrm", "in_col", "in_uv", "in_spec")])
        tex = self._white
        if model.atlas is not None:
            img = model.atlas.convertToFormat(QtGui.QImage.Format_RGB888)
            ptr = img.constBits()
            raw = bytes(ptr)[: img.bytesPerLine() * img.height()]
            if img.bytesPerLine() != img.width() * 3:                  # fjern linjepadding
                rows = [raw[y * img.bytesPerLine(): y * img.bytesPerLine() + img.width() * 3] for y in range(img.height())]
                raw = b"".join(rows)
            tex = self.ctx.texture((img.width(), img.height()), 3, raw)
            tex.build_mipmaps()
            tex.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
            tex.anisotropy = 8.0
        self._cache[key] = (vbo, vao, tex, len(data))
        self._restore_qt_state()
        return self._cache[key]

    def draw(self, fbo_id: int, size_px: tuple, size_logical: tuple, model, R, f, right, up, zoom: float, env) -> None:
        ctx = self.ctx
        fbo = ctx.detect_framebuffer(fbo_id)
        fbo.viewport = (0, 0, size_px[0], size_px[1])
        fbo.use()
        vbo, vao, tex, n = self._upload(model)
        ctx.enable(moderngl.DEPTH_TEST)
        ctx.disable(moderngl.CULL_FACE)
        fbo.depth_mask = True
        fbo.scissor = None
        ctx.depth_func = "<"
        fbo.color_mask = (False, False, False, False)                  # bare tøm dybde: bakgrunnen er allerede tegnet
        fbo.clear(depth=1.0)
        fbo.color_mask = (True, True, True, True)
        fbo.use()
        pr = _Safe(self.prog)
        pr["uR"].write(np.asarray(R, "f4").T.tobytes())               # GLSL er kolonnemajor
        pr["uRight"].value = tuple(float(x) for x in right)
        pr["uUp"].value = tuple(float(x) for x in up)
        pr["uF"].value = tuple(float(x) for x in f)
        pr["uZoom"].value = float(zoom)
        pr["uDepth"].value = float(model.radius * 4.0)
        pr["uSize"].value = (float(size_logical[0]), float(size_logical[1]))
        pr["uLight"].value = tuple(float(x) for x in env.light)
        pr["uLightCol"].value = env.light_col
        pr["uSky"].value = env.sky
        pr["uGround"].value = env.ground
        pr["uRim"].value = env.rim
        tex.use(0)
        pr["uTex"].value = 0
        vao.render(moderngl.TRIANGLES)
        ctx.disable(moderngl.DEPTH_TEST)
        ctx.enable(moderngl.BLEND)
        self._restore_qt_state()
