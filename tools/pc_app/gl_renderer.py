"""GPU-scene (OpenGL 3.3 via moderngl): perspektivkamera, prosedyrisk himmel/planet/terreng, skygge-kart med myk PCF,
PBR-lignende materialer (GGX, metall, himmelrefleksjon), eksosflamme, HDR + bloom + ACES-tonemapping.

Hele scenen (bakgrunn, bakke, modell, flamme) tegnes her; piler, spor og HUD tegnes etterpå med QPainter. Kameraet er
perspektiv med samme projeksjon i Python (GLScene3D._proj) og i GLSL (projectW), så overlegg treffer nøyaktig.
"""
from __future__ import annotations

import math
import time

import moderngl
import numpy as np
from PySide6 import QtGui

from .models3d import get_scenery

PERSP_DIST_R = 7.0          # kameraavstand i modellradier
SHADOW_RES = 2048


def _n(v):
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


# id: 0 dag/oppskytingsrampe, 1 bane, 2 måne, 3 studio
GL_ENVS = {
    "Studio lys": dict(id=3, light=_n((-0.35, -0.5, 0.8)), sun=(3.4, 3.3, 3.2), amb_sky=(0.62, 0.64, 0.68), amb_gnd=(0.36, 0.37, 0.39), ground=True, cam_light=True, soft=3.6, fill=0.30),
    "Studio mørk": dict(id=4, light=_n((-0.35, -0.5, 0.8)), sun=(4.2, 4.1, 4.0), amb_sky=(0.30, 0.32, 0.38), amb_gnd=(0.07, 0.07, 0.09), ground=True, cam_light=True, soft=3.6, fill=0.30),
    "Lav bane": dict(id=1, light=_n((-0.40, 0.55, 0.45)), sun=(11.0, 10.0, 8.8), amb_sky=(0.16, 0.20, 0.32), amb_gnd=(0.22, 0.38, 0.70), ground=False),
    "Oppskytingsrampe": dict(id=0, light=_n((-0.45, 0.60, 0.55)), sun=(8.0, 7.3, 6.3), amb_sky=(0.42, 0.58, 0.85), amb_gnd=(0.20, 0.24, 0.14), ground=True),
    "Månen": dict(id=2, light=_n((-0.55, 0.50, 0.30)), sun=(8.0, 7.6, 6.9), amb_sky=(0.07, 0.07, 0.09), amb_gnd=(0.22, 0.21, 0.20), ground=True),
}

COMMON = """
#version 330
uniform vec3 uRight;
uniform vec3 uUp;
uniform vec3 uF;
uniform float uZoom;
uniform float uD;
uniform float uNear;
uniform float uFar;
uniform vec2 uSize;
vec4 projectW(vec3 w) {
    float zd = dot(w, uF) + uD;
    float s = uD / zd;
    vec2 ndc = vec2(dot(w, uRight) * uZoom * s / (uSize.x * 0.5), (dot(w, uUp) * uZoom * s - 10.0) / (uSize.y * 0.5));
    float zn = (uFar + uNear) / (uFar - uNear) - 2.0 * uFar * uNear / ((uFar - uNear) * zd);
    return vec4(ndc * zd, zn * zd, zd);
}
vec3 camPos() { return -uF * uD; }
"""

NOISE = """
const float PI = 3.14159265;
float hash(vec3 p) { p = fract(p * 0.3183099 + 0.1); p *= 17.0; return fract(p.x * p.y * p.z * (p.x + p.y + p.z)); }
float noise(vec3 x) {
    vec3 i = floor(x); vec3 f = fract(x); f = f * f * (3.0 - 2.0 * f);
    return mix(mix(mix(hash(i + vec3(0,0,0)), hash(i + vec3(1,0,0)), f.x), mix(hash(i + vec3(0,1,0)), hash(i + vec3(1,1,0)), f.x), f.y),
               mix(mix(hash(i + vec3(0,0,1)), hash(i + vec3(1,0,1)), f.x), mix(hash(i + vec3(0,1,1)), hash(i + vec3(1,1,1)), f.x), f.y), f.z);
}
float fbm(vec3 p) { float a = 0.5, s = 0.0; for (int i = 0; i < 5; i++) { s += a * noise(p); p = p * 2.03 + vec3(1.7, 9.2, 3.1); a *= 0.5; } return s; }
float fbm3(vec3 p) { float a = 0.5, s = 0.0; for (int i = 0; i < 3; i++) { s += a * noise(p); p = p * 2.03 + vec3(1.7, 9.2, 3.1); a *= 0.5; } return s; }
"""

ENVLIB = """
uniform int uEnv;
uniform vec3 uSunDir;
uniform vec3 uSunCol;
uniform vec3 uAmbSky;
uniform vec3 uAmbGnd;
uniform float uTime;
uniform vec3 uFillDir;
uniform vec3 uFillCol;
uniform float uSoft;

vec3 starField(vec3 d) {
    vec3 p = d * 220.0; vec3 c = floor(p);
    float h = hash(c); float s = step(0.988, h);
    vec3 f = fract(p) - 0.5;
    float m = s * smoothstep(0.38, 0.0, length(f));
    return vec3(m) * (0.5 + 1.6 * hash(c + 7.0)) * vec3(1.0, 0.92 + 0.08 * hash(c + 3.0), 0.8 + 0.2 * hash(c + 5.0)) * (0.85 + 0.15 * sin(uTime * 2.0 + h * 50.0));
}

vec3 planetColor(vec3 n, vec3 d, vec3 L) {
    float day = smoothstep(-0.12, 0.35, dot(n, L));
    vec3 q = n.yzx * 2.6;
    float land = smoothstep(0.50, 0.56, fbm(q));
    float lat = abs(n.z * 0.4 + n.y * 0.3);
    vec3 ocean = vec3(0.015, 0.09, 0.30) * (0.8 + 0.4 * fbm3(n * 9.0));
    vec3 ground = mix(vec3(0.13, 0.27, 0.07), vec3(0.45, 0.36, 0.20), smoothstep(0.35, 0.7, fbm(n * 6.0 + 3.0)));
    ground = mix(ground, vec3(0.9), smoothstep(0.55, 0.7, lat));
    vec3 surf = mix(ocean, ground, land);
    float cl = smoothstep(0.52, 0.78, fbm(n.zxy * 4.2 + vec3(uTime * 0.01, 0.0, 0.0)));
    surf = mix(surf, vec3(1.0), cl * 0.9);
    vec3 H = normalize(L - d);
    float sp = pow(max(dot(n, H), 0.0), 90.0) * (1.0 - land) * (1.0 - cl);
    vec3 col = surf * (0.01 + 1.9 * day) + vec3(1.0, 0.95, 0.85) * sp * 1.5 * day;
    float rim = pow(1.0 - max(dot(n, -d), 0.0), 3.0);
    col += vec3(0.25, 0.5, 1.0) * rim * (0.15 + 1.6 * day);
    float city = step(0.62, fbm(n * 28.0)) * step(0.55, fbm(n * 5.0 + 3.0)) * (1.0 - day) * land;
    return col + vec3(1.0, 0.75, 0.35) * city * 0.6;
}

vec3 orbitSky(vec3 d, bool full) {
    vec3 L = uSunDir;
    vec3 C = vec3(0.0, 0.0, -1.18);
    float b = dot(d, C);
    float cc = dot(C, C) - 1.0;
    float disc = b * b - cc;
    vec3 col = vec3(0.0);
    float sd = max(dot(d, L), 0.0);
    bool hit = disc > 0.0 && b > 0.0;
    if (!hit) {
        if (full) col += starField(d) * (1.0 - smoothstep(0.3, 0.97, sd) * 0.6);
        float dmin = sqrt(max(dot(C, C) - b * b, 0.0));
        float g = exp(-max(dmin - 1.0, 0.0) * 55.0) * step(0.0, b);
        float lit = smoothstep(-0.25, 0.4, dot(normalize(d * b - C), L));
        col += vec3(0.25, 0.55, 1.0) * g * (0.1 + 2.2 * lit);
        if (full) col += vec3(1.0, 0.95, 0.85) * (smoothstep(0.99955, 0.99985, sd) * 45.0 + pow(sd, 60.0) * 0.6 + pow(sd, 6.0) * 0.06);
    } else {
        float t = b - sqrt(disc);
        vec3 n = normalize(d * t - C);
        col = planetColor(n, d, L);
    }
    return col;
}

vec3 daySky(vec3 d, bool full) {
    float z = d.z;
    vec3 hor = vec3(0.78, 0.87, 0.96);
    vec3 zen = vec3(0.16, 0.38, 0.82);
    vec3 col = mix(hor, zen, pow(clamp(z, 0.0, 1.0), 0.45));
    float sd = max(dot(d, uSunDir), 0.0);
    col += vec3(1.0, 0.85, 0.6) * (pow(sd, 8.0) * 0.35 + pow(sd, 64.0) * 0.5);
    if (full) {
        col += vec3(1.0, 0.95, 0.85) * smoothstep(0.99965, 0.9999, sd) * 40.0;
        if (z > 0.015) {
            vec2 cp = d.xy / (z + 0.12) * 1.3 + vec2(uTime * 0.01, 0.0);
            float c = smoothstep(0.50, 0.78, fbm(vec3(cp, 1.3)));
            float shade = 0.75 + 0.25 * smoothstep(0.4, 0.8, fbm(vec3(cp * 1.0 + 0.15, 4.0)));
            col = mix(col, mix(vec3(0.62, 0.68, 0.78), vec3(1.0), shade) * (0.8 + 0.5 * pow(sd, 3.0)), c * smoothstep(0.015, 0.2, z));
        }
        float az = atan(d.y, d.x);
        float h1 = 0.035 + 0.05 * fbm(vec3(az * 2.2, 1.0, 0.0)) + 0.03 * fbm(vec3(az * 7.0, 3.0, 0.0));
        float h2 = 0.015 + 0.04 * fbm(vec3(az * 3.1, 8.0, 0.0));
        if (z < h1 && z > -0.2) col = mix(col, mix(vec3(0.30, 0.38, 0.48), hor, 0.55), 0.92);
        if (z < h2 && z > -0.2) col = mix(col, mix(vec3(0.20, 0.28, 0.30), hor, 0.35), 0.95);
    }
    if (z < 0.0) col = mix(col, vec3(0.30, 0.42, 0.18), smoothstep(0.0, -0.08, z));
    return col;
}

vec3 moonSky(vec3 d, bool full) {
    vec3 col = vec3(0.0);
    float sd = max(dot(d, uSunDir), 0.0);
    if (full) {
        col += starField(d);
        vec3 E = normalize(vec3(0.45, -0.62, 0.40));
        float ed = acos(clamp(dot(d, E), -1.0, 1.0));
        float R = 0.075;
        if (ed < R) {
            vec2 q = vec2(dot(d - E * dot(d, E), normalize(cross(E, vec3(0, 0, 1)))), dot(d - E * dot(d, E), cross(normalize(cross(E, vec3(0, 0, 1))), E))) / R;
            float zq = sqrt(max(1.0 - dot(q, q), 0.0));
            vec3 n = normalize(vec3(q, zq));
            col = planetColor(vec3(n.x, n.z, n.y) * vec3(1, 1, 1), -vec3(0, 1, 0), normalize(vec3(-0.4, 0.8, 0.45)));
        } else {
            float g = exp(-(ed - R) * 40.0);
            col += vec3(0.25, 0.5, 1.0) * g * 0.35;
        }
        col += vec3(1.0, 0.97, 0.9) * (smoothstep(0.99955, 0.99985, sd) * 45.0 + pow(sd, 60.0) * 0.4);
    }
    return col;
}

vec3 studioBg() { return uEnv == 3 ? vec3(0.70, 0.72, 0.76) : vec3(0.050, 0.055, 0.068); }

vec3 studioSky(vec3 d, bool full) {
    vec3 bg = studioBg();
    if (full) return bg * (1.0 - (uEnv == 3 ? 0.20 : 0.55) * clamp(d.z, 0.0, 1.0));
    // myke lysbokser: kun synlige i blanke overflaters refleksjoner
    float s1 = smoothstep(0.55, 0.95, dot(d, normalize(vec3(-0.5, -0.6, 0.7))));
    float s2 = smoothstep(0.60, 0.95, dot(d, normalize(vec3(0.8, 0.2, 0.5))));
    float s3 = smoothstep(0.70, 0.98, dot(d, vec3(0.0, 0.0, 1.0)));
    float k = uEnv == 3 ? 1.0 : 0.6;
    return bg * 0.9 + (vec3(1.0, 0.98, 0.95) * s1 * 1.1 + vec3(0.85, 0.9, 1.0) * s2 * 0.6 + vec3(1.0) * s3 * 0.5) * k;
}

vec3 envSky(vec3 d, bool full) {
    if (uEnv == 0) return daySky(d, full);
    if (uEnv == 1) return orbitSky(d, full);
    if (uEnv == 2) return moonSky(d, full);
    return studioSky(d, full);
}
"""

SHADOWLIB = """
uniform vec3 uLR;
uniform vec3 uLU;
uniform vec3 uLF;
uniform float uLE;
uniform float uLZ;
vec3 lightProj(vec3 w) { return vec3(dot(w, uLR) / uLE, dot(w, uLU) / uLE, dot(w, uLF) / uLZ); }
"""

SHADOW_VS = "#version 330\n" + SHADOWLIB + """
in vec3 in_pos;
uniform mat3 uR; uniform float uScl; uniform vec3 uOff;
void main() { gl_Position = vec4(lightProj(uR * in_pos * uScl + uOff), 1.0); }
"""
SHADOW_FS = "#version 330\nvoid main() {}\n"

MODEL_VS = COMMON + """
in vec3 in_pos; in vec3 in_nrm; in vec3 in_col; in vec2 in_uv; in float in_spec; in float in_emis;
uniform mat3 uR; uniform float uScl; uniform vec3 uOff;
out vec3 v_p; out vec3 v_no;
out vec3 v_w; out vec3 v_n; out vec3 v_col; out vec2 v_uv; out float v_spec; out float v_emis;
void main() {
    v_p = in_pos * uScl; v_no = in_nrm;
    v_w = uR * in_pos * uScl + uOff; v_n = uR * in_nrm; v_col = in_col; v_uv = in_uv; v_spec = in_spec; v_emis = in_emis;
    gl_Position = projectW(v_w);
}
"""

PBR = SHADOWLIB + """
uniform sampler2DShadow uShadow;
float shadowAt(vec3 w, vec3 n) {
    vec3 ls = lightProj(w + n * 0.4);
    if (abs(ls.x) > 0.98 || abs(ls.y) > 0.98) return 1.0;
    vec3 uvz = vec3(ls.xy * 0.5 + 0.5, ls.z * 0.5 + 0.5 - 0.0025);
    float texel = 1.0 / 2048.0;
    float s = 0.0;
    for (int i = -3; i <= 3; i++) for (int j = -3; j <= 3; j++) s += texture(uShadow, vec3(uvz.xy + vec2(i, j) * texel * uSoft, uvz.z));
    return s / 49.0;
}
"""

MODEL_FS = COMMON + NOISE + ENVLIB + PBR + """
in vec3 v_p; in vec3 v_no;
in vec3 v_w; in vec3 v_n; in vec3 v_col; in vec2 v_uv; in float v_spec; in float v_emis;
uniform sampler2D uTex;
uniform float uGroundZ;
uniform float uR0;
out vec4 fragColor;
void main() {
    vec3 N = normalize(v_n);
    vec3 V = normalize(camPos() - v_w);
    if (dot(N, V) < 0.0) N = -N;
    vec3 L = uSunDir;
    float rough = clamp(1.0 - v_spec * 0.85, 0.10, 1.0);
    float metal = smoothstep(0.55, 0.92, v_spec);
    vec3 alb = pow(v_col * texture(uTex, v_uv).rgb, vec3(2.2));
    float lum = dot(alb, vec3(0.299, 0.587, 0.114));
    alb = mix(vec3(lum), alb, 0.82);                                  // mindre «leke-aktige» farger
    // --- prosedyrisk overflatedetalj (i objektrommet, så den følger modellen) ---
    vec3 P = v_p * 12.0 / uR0;
    float fine = fbm3(P * 6.0);
    alb *= 0.78 + 0.34 * fbm3(P * 0.9);                               // storskala flekker/slitasje
    alb *= 0.92 + 0.16 * fine;
    if (v_spec > 0.45 && v_emis < 0.01) {
        vec3 an = abs(v_no);
        vec2 gq = an.x > an.y && an.x > an.z ? P.yz : (an.y > an.z ? P.xz : P.xy);
        vec2 cell = fract(gq * 0.55 + 0.5) - 0.5;
        float edge = min(0.5 - abs(cell.x), 0.5 - abs(cell.y));
        float seam = 1.0 - smoothstep(0.0, 0.018, edge);                // panelskjøter
        alb *= 1.0 - 0.14 * seam;
        vec2 rv = abs(fract(gq * 0.55 * 6.0 + 0.5) - 0.5);
        float rivet = smoothstep(0.07, 0.03, length(fract(gq * 3.3) - 0.5)) * step(edge, 0.05) * step(0.02, edge);
        alb *= 1.0 + 0.08 * rivet;
        rough += 0.25 * seam;
        N = normalize(N + (v_no * 0.0));
    }
    float e0 = fbm3(P * 14.0);
    vec3 gB = vec3(fbm3(P * 14.0 + vec3(0.05, 0, 0)) - e0, fbm3(P * 14.0 + vec3(0, 0.05, 0)) - e0, fbm3(P * 14.0 + vec3(0, 0, 0.05)) - e0) / 0.05;
    N = normalize(N + (gB - N * dot(gB, N)) * (0.015 + 0.03 * metal));
    rough = clamp(rough + 0.22 * (fine - 0.5), 0.08, 1.0);
    vec3 F0 = mix(vec3(0.04), alb, metal);
    vec3 diff = alb * (1.0 - metal);
    float ndl = max(dot(N, L), 0.0);
    float ndv = max(dot(N, V), 1e-3);
    vec3 H = normalize(L + V);
    float ndh = max(dot(N, H), 0.0), vdh = max(dot(V, H), 0.0);
    float rd = max(rough, 0.28);
    float a = rd * rd, a2 = a * a;
    float dd = ndh * ndh * (a2 - 1.0) + 1.0;
    float D = a2 / (PI * dd * dd);
    float k = (rough + 1.0) * (rough + 1.0) / 8.0;
    float G = (ndl / (ndl * (1.0 - k) + k)) * (ndv / (ndv * (1.0 - k) + k));
    vec3 F = F0 + (1.0 - F0) * pow(1.0 - vdh, 5.0);
    vec3 spec = min(D * G * F / max(4.0 * ndl * ndv, 1e-3), vec3(3.0));
    float sh = ndl > 0.0 ? shadowAt(v_w, N) : 0.0;
    vec3 direct = (diff / PI + spec) * uSunCol * ndl * sh + diff / PI * uFillCol * max(dot(N, uFillDir), 0.0);
    float ao = 1.0;
    if (uEnv != 1) ao = mix(0.55, 1.0, smoothstep(uGroundZ, uGroundZ + uR0 * 1.1, v_w.z));
    ao *= 0.78 + 0.22 * smoothstep(-0.5, 0.8, dot(N, vec3(0, 0, 1)) * 0.5 + 0.5);
    vec3 amb = mix(uAmbGnd, uAmbSky, N.z * 0.5 + 0.5);
    vec3 R_ = reflect(-V, N);
    vec3 refl = envSky(R_, false);
    vec3 Fe = F0 + (max(vec3(1.0 - rough), F0) - F0) * pow(1.0 - ndv, 5.0);
    vec3 col = direct + diff * amb * ao * 1.2 + refl * Fe * ao * (0.4 + 0.6 * sh);
    col += alb * v_emis * 5.0;
    fragColor = vec4(col, 1.0);
}
"""

GROUND_VS = COMMON + """
in vec2 in_xy;
uniform float uGSize;
uniform float uGroundZ;
out vec3 v_w;
void main() { v_w = vec3(in_xy * uGSize, uGroundZ); gl_Position = projectW(v_w); }
"""

GROUND_FS = COMMON + NOISE + ENVLIB + PBR + """
in vec3 v_w;
uniform float uR0;
uniform float uGroundZ;
out vec4 fragColor;
float craters(vec2 p) {
    float s = 0.0;
    vec2 ip = floor(p), fp = fract(p);
    for (int j = -1; j <= 1; j++) for (int i = -1; i <= 1; i++) {
        vec2 g = vec2(i, j);
        vec3 h = vec3(hash(vec3(ip + g, 1.0)), hash(vec3(ip + g, 2.0)), hash(vec3(ip + g, 3.0)));
        float r = 0.15 + 0.35 * h.z;
        if (h.z < 0.35) continue;
        float d = length(fp - g - h.xy) / r;
        s += smoothstep(0.75, 1.0, d) * smoothstep(1.35, 1.0, d) * 0.5 - 0.35 * smoothstep(1.0, 0.0, d);
    }
    return s;
}
void main() {
    vec2 q = v_w.xy / uR0;
    float r = length(q);
    vec3 alb; float fog = 0.0;
    vec3 V = normalize(camPos() - v_w);
    float dist = length(camPos() - v_w) / uR0;
    if (uEnv == 0) {
        float nz = fbm(vec3(q * 0.35, 1.0));
        vec3 grass = mix(vec3(0.07, 0.12, 0.04), vec3(0.19, 0.25, 0.08), nz);
        grass *= 0.8 + 0.4 * noise(vec3(q * 6.0, 2.0));
        vec3 dirt = mix(vec3(0.22, 0.17, 0.11), vec3(0.30, 0.23, 0.15), nz);
        vec3 conc = vec3(0.26) * (0.85 + 0.3 * noise(vec3(q * 4.0, 5.0)));
        vec2 g = abs(fract(q * 1.1) - 0.5);
        conc *= 1.0 - 0.35 * smoothstep(0.47, 0.5, max(g.x, g.y));
        conc *= 1.0 - 0.6 * smoothstep(2.0, 0.2, r) * (0.6 + 0.4 * noise(vec3(q * 3.0, 9.0)));
        float ring = smoothstep(0.05, 0.0, abs(r - 2.5));
        conc = mix(conc, vec3(0.8, 0.62, 0.05), ring);
        float ang = atan(q.y, q.x);
        float spokes = smoothstep(0.05, 0.0, abs(fract(ang / (PI / 2.0) + 0.5) - 0.5) * r - 0.05) * step(2.6, r) * step(r, 3.4);
        conc = mix(conc, vec3(0.75), spokes * 0.8);
        alb = mix(grass, dirt, smoothstep(3.5, 4.6, 1.0 / max(1.0, 1.0)) * 0.0 + smoothstep(5.2, 3.6, r) * 0.9);
        alb = mix(alb, conc, smoothstep(3.7, 3.4, r));
        fog = 1.0 - exp(-dist * 0.008);
    } else if (uEnv == 2) {
        float cr = craters(q * 0.35) + 0.5 * craters(q * 1.2 + 7.0) + 0.25 * craters(q * 3.7 + 3.0);
        float nz = fbm(vec3(q * 0.5, 3.0));
        alb = vec3(0.30, 0.29, 0.27) * (0.55 + 0.7 * nz) * clamp(1.0 + 0.7 * cr, 0.45, 1.5);
        alb *= 1.0 + 0.2 * noise(vec3(q * 12.0, 1.0));
    } else {
        alb = uEnv == 3 ? vec3(0.66) : vec3(0.030);
    }
    vec3 N = vec3(0, 0, 1);
    float sh = shadowAt(v_w, N);
    float ndl = max(dot(N, uSunDir), 0.0);
    vec3 col = alb * (uSunCol / PI * ndl * sh + mix(uAmbGnd, uAmbSky, 0.75) + uFillCol / PI * max(dot(N, uFillDir), 0.0));
    if (uEnv == 0) {
        col = mix(col, daySky(normalize(vec3(-V.xy, 0.01)), false) * 0.95, fog);
    } else if (uEnv >= 3) {
        float blob = exp(-dot(q, q) / 2.2);
        col *= 1.0 - (uEnv == 3 ? 0.30 : 0.55) * blob;                       // myk kontaktskygge/okklusjon
        col += (uEnv == 3 ? vec3(0.04) : vec3(0.015)) * exp(-dot(q, q) / 40.0); // svakt spotlys på gulvet
        col = mix(studioBg(), col, smoothstep(26.0, 7.0, r));
    }
    fragColor = vec4(col, 1.0);
}
"""

FULL_VS = "#version 330\nout vec2 uv;\nvoid main() { vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2); uv = p; gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0); }\n"

SKY_FS = COMMON + NOISE + ENVLIB + """
in vec2 uv;
uniform vec2 uPix;
out vec4 fragColor;
void main() {
    vec2 ndc = uv * 2.0 - 1.0;
    float xp = ndc.x * uSize.x * 0.5;
    float yp = ndc.y * uSize.y * 0.5 + 10.0;
    vec3 d = normalize(uF + uRight * (xp / (uZoom * uD)) + uUp * (yp / (uZoom * uD)));
    fragColor = vec4(envSky(d, true), 1.0);
}
"""

FLAME_VS = COMMON + """
in vec2 in_ta;
uniform mat3 uR;
uniform vec3 uNoz; uniform vec3 uDir; uniform float uLen; uniform float uRad; uniform float uScale;
out float v_t; out float v_a; out vec3 v_w; out vec3 v_rad;
void main() {
    float t = in_ta.x, a = in_ta.y;
    vec3 d = normalize(uDir);
    vec3 p1 = normalize(cross(d, abs(d.z) < 0.9 ? vec3(0, 0, 1) : vec3(1, 0, 0)));
    vec3 p2 = cross(d, p1);
    float rad = uRad * uScale * (0.75 + 0.5 * sin(t * 2.2)) * (1.0 - t * t * 0.9);
    vec3 radial = p1 * cos(a) + p2 * sin(a);
    vec3 pb = uNoz + d * t * uLen + radial * rad;
    v_w = uR * pb; v_rad = uR * radial; v_t = t; v_a = a;
    gl_Position = projectW(v_w);
}
"""

FLAME_FS = COMMON + NOISE + """
in float v_t; in float v_a; in vec3 v_w; in vec3 v_rad;
uniform float uTime; uniform float uInt; uniform float uHot;
out vec4 fragColor;
void main() {
    vec3 V = normalize(camPos() - v_w);
    float ndv = abs(dot(normalize(v_rad), V));
    float tur = fbm3(vec3(v_t * 7.0 - uTime * 22.0, cos(v_a) * 2.0, sin(v_a) * 2.0));
    float diamonds = 0.75 + 0.5 * pow(abs(sin(v_t * 26.0 + 0.5)), 3.0) * (1.0 - v_t);
    float alpha = pow(ndv, 1.4) * pow(1.0 - v_t, 1.4) * (0.45 + 1.0 * tur) * diamonds * smoothstep(0.0, 0.03, v_t);
    vec3 cold = mix(vec3(1.0, 0.30, 0.04), vec3(1.0, 0.75, 0.30), pow(1.0 - v_t, 2.0));
    vec3 hot = vec3(0.65, 0.80, 1.0);
    vec3 col = mix(cold, hot, uHot * pow(1.0 - v_t, 1.5));
    fragColor = vec4(col * alpha * uInt * 4.5, 1.0);
}
"""

DOWN_FS = """
#version 330
in vec2 uv; uniform sampler2D uTex; uniform vec2 uTexel; uniform float uThresh; uniform int uFirst; out vec4 o;
vec3 tap(vec2 p) {
    vec3 c = texture(uTex, p).rgb;
    if (uFirst == 1) { float l = max(c.r, max(c.g, c.b)); c *= max(l - uThresh, 0.0) / max(l, 1e-4); c = min(c, vec3(30.0)); }
    return c;
}
void main() {
    vec3 c = tap(uv) * 4.0 + tap(uv + uTexel * vec2(-1, -1)) + tap(uv + uTexel * vec2(1, -1)) + tap(uv + uTexel * vec2(-1, 1)) + tap(uv + uTexel * vec2(1, 1));
    o = vec4(c / 8.0, 1.0);
}
"""
UP_FS = """
#version 330
in vec2 uv; uniform sampler2D uTex; uniform vec2 uTexel; out vec4 o;
void main() {
    vec3 c = texture(uTex, uv).rgb * 4.0
        + (texture(uTex, uv + uTexel * vec2(-1, 0)).rgb + texture(uTex, uv + uTexel * vec2(1, 0)).rgb + texture(uTex, uv + uTexel * vec2(0, -1)).rgb + texture(uTex, uv + uTexel * vec2(0, 1)).rgb) * 2.0
        + texture(uTex, uv + uTexel * vec2(-1, -1)).rgb + texture(uTex, uv + uTexel * vec2(1, -1)).rgb + texture(uTex, uv + uTexel * vec2(-1, 1)).rgb + texture(uTex, uv + uTexel * vec2(1, 1)).rgb;
    o = vec4(c / 16.0 * 0.9, 1.0);
}
"""
COMP_FS = """
#version 330
in vec2 uv; uniform sampler2D uScene; uniform sampler2D uBloom; uniform float uExposure; out vec4 o;
vec3 aces(vec3 x) { return clamp((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0, 1.0); }
void main() {
    vec3 c = texture(uScene, uv).rgb + texture(uBloom, uv).rgb * 0.32;
    c = aces(c * uExposure);
    c = pow(c, vec3(1.0 / 2.2));
    float v = length(uv - 0.5);
    c *= 1.0 - 0.16 * smoothstep(0.4, 0.9, v);
    c = mix(c, c * vec3(1.03, 1.0, 0.97), 0.5);
    o = vec4(c, 1.0);
}
"""


class GLSceneRenderer:
    def __init__(self, ctx: moderngl.Context) -> None:
        self.ctx = ctx
        self.t0 = time.monotonic()
        self.p_shadow = ctx.program(vertex_shader=SHADOW_VS, fragment_shader=SHADOW_FS)
        self.p_model = ctx.program(vertex_shader=MODEL_VS, fragment_shader=MODEL_FS)
        self.p_ground = ctx.program(vertex_shader=GROUND_VS, fragment_shader=GROUND_FS)
        self.p_sky = ctx.program(vertex_shader=FULL_VS, fragment_shader=SKY_FS)
        self.p_flame = ctx.program(vertex_shader=FLAME_VS, fragment_shader=FLAME_FS)
        self.p_down = ctx.program(vertex_shader=FULL_VS, fragment_shader=DOWN_FS)
        self.p_up = ctx.program(vertex_shader=FULL_VS, fragment_shader=UP_FS)
        self.p_comp = ctx.program(vertex_shader=FULL_VS, fragment_shader=COMP_FS)
        self.vao_sky = ctx.vertex_array(self.p_sky, [])
        self.vao_down = ctx.vertex_array(self.p_down, [])
        self.vao_up = ctx.vertex_array(self.p_up, [])
        self.vao_comp = ctx.vertex_array(self.p_comp, [])
        quad = np.array([-1, -1, 1, -1, 1, 1, -1, -1, 1, 1, -1, 1], "f4")
        self.vao_ground = ctx.vertex_array(self.p_ground, [(ctx.buffer(quad.tobytes()), "2f", "in_xy")])
        self._build_flame_mesh()
        self.shadow_tex = ctx.depth_texture((SHADOW_RES, SHADOW_RES))
        self.shadow_tex.compare_func = "<="
        self.shadow_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.shadow_tex.repeat_x = False
        self.shadow_tex.repeat_y = False
        self.shadow_fbo = ctx.framebuffer(depth_attachment=self.shadow_tex)
        self._white = ctx.texture((1, 1), 3, bytes([255, 255, 255]))
        self._cache: dict[int, tuple] = {}
        self._size = None
        self._restore_qt_state()

    # ---- hjelpere ----
    @staticmethod
    def _restore_qt_state() -> None:
        """Rydd opp etter moderngl så Qts QPainter fortsetter fra kjent tilstand (alignment, program, VAO, blend, ...)."""
        qctx = QtGui.QOpenGLContext.currentContext()
        if qctx is None:
            return
        fn = qctx.extraFunctions()
        fn.glPixelStorei(0x0CF5, 4)
        fn.glUseProgram(0)
        fn.glBindVertexArray(0)
        fn.glBindBuffer(0x8892, 0)
        fn.glBindBuffer(0x8893, 0)
        for unit in (3, 2, 1, 0):
            fn.glActiveTexture(0x84C0 + unit)
            fn.glBindTexture(0x0DE1, 0)
        fn.glDisable(0x0B71)      # DEPTH_TEST
        fn.glDisable(0x0B44)      # CULL_FACE
        fn.glEnable(0x0BE2)       # BLEND
        fn.glBlendFunc(1, 0x0303)
        fn.glDepthMask(1)
        fn.glColorMask(1, 1, 1, 1)

    def _build_flame_mesh(self) -> None:
        nt, na = 18, 28
        verts, idx = [], []
        for i in range(nt + 1):
            for j in range(na):
                verts.append((i / nt, 2 * math.pi * j / na))
        for i in range(nt):
            for j in range(na):
                a, b = i * na + j, i * na + (j + 1) % na
                c, d = (i + 1) * na + j, (i + 1) * na + (j + 1) % na
                idx += [a, b, d, a, d, c]
        vbo = self.ctx.buffer(np.array(verts, "f4").tobytes())
        ibo = self.ctx.buffer(np.array(idx, "i4").tobytes())
        self.vao_flame = self.ctx.vertex_array(self.p_flame, [(vbo, "2f", "in_ta")], ibo)

    def _upload(self, model):
        key = id(model)
        if key in self._cache:
            return self._cache[key]
        c = model.corners
        vn = model.vnormals if model.vnormals is not None else np.repeat(model.normals[:, None, :], 4, axis=1)
        uv = model.uv if model.uv is not None else np.zeros((len(c), 4, 2))
        spec = model.spec if model.spec is not None else np.full(len(c), 0.25)
        emis = model.emis if model.emis is not None else np.zeros(len(c))
        col = model.colors / 255.0
        verts, pos_only = [], []
        for fi in range(len(c)):
            q = c[fi]
            tris = [(0, 1, 2)]
            if not (np.allclose(q[2], q[3]) or np.allclose(q[3], q[0])):
                tris.append((0, 2, 3))
            for t in tris:
                for k in t:
                    verts.append([*q[k], *vn[fi, k], *col[fi], *uv[fi, k], spec[fi], emis[fi]])
                    pos_only.append(q[k])
        data = np.asarray(verts, "f4")
        vbo = self.ctx.buffer(data.tobytes())
        vao = self.ctx.vertex_array(self.p_model, [(vbo, "3f 3f 3f 2f 1f 1f", "in_pos", "in_nrm", "in_col", "in_uv", "in_spec", "in_emis")])
        pbo = self.ctx.buffer(np.asarray(pos_only, "f4").tobytes())
        svao = self.ctx.vertex_array(self.p_shadow, [(pbo, "3f", "in_pos")])
        tex = self._white
        if model.atlas is not None:
            img = model.atlas.convertToFormat(QtGui.QImage.Format_RGB888)
            raw = bytes(img.constBits())[: img.bytesPerLine() * img.height()]
            if img.bytesPerLine() != img.width() * 3:
                raw = b"".join(raw[y * img.bytesPerLine(): y * img.bytesPerLine() + img.width() * 3] for y in range(img.height()))
            tex = self.ctx.texture((img.width(), img.height()), 3, raw)
            tex.build_mipmaps()
            tex.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
            tex.anisotropy = 8.0
        self._cache[key] = (vao, svao, tex)
        self._restore_qt_state()
        return self._cache[key]

    def _targets(self, w: int, h: int) -> None:
        if self._size == (w, h):
            return
        ctx = self.ctx
        self._size = (w, h)
        self.msaa = ctx.framebuffer([ctx.renderbuffer((w, h), 4, samples=4, dtype="f2")], ctx.depth_renderbuffer((w, h), samples=4))
        self.res_tex = ctx.texture((w, h), 4, dtype="f2")
        self.res_tex.repeat_x = self.res_tex.repeat_y = False
        self.res_fbo = ctx.framebuffer([self.res_tex])
        self.levels = []
        lw, lh = w, h
        for _ in range(5):
            lw, lh = max(lw // 2, 1), max(lh // 2, 1)
            t = ctx.texture((lw, lh), 4, dtype="f2")
            t.repeat_x = t.repeat_y = False
            self.levels.append((t, ctx.framebuffer([t]), (lw, lh)))

    def _cam(self, prog, f, right, up, zoom, size, radius) -> None:
        for name, val in (("uRight", right), ("uUp", up), ("uF", f)):
            if name in prog:
                prog[name].value = tuple(float(x) for x in val)
        D = PERSP_DIST_R * radius
        for name, val in (("uZoom", zoom), ("uD", D), ("uNear", 0.5 * radius), ("uFar", 900.0 * radius)):
            if name in prog:
                prog[name].value = float(val)
        if "uSize" in prog:
            prog["uSize"].value = (float(size[0]), float(size[1]))

    def _env_uniforms(self, prog, env: dict, t: float) -> None:
        def setv(n, v):
            if n in prog:
                prog[n].value = v
        setv("uEnv", env["id"])
        setv("uSunDir", tuple(float(x) for x in env["light"]))
        setv("uSunCol", tuple(env["sun"]))
        setv("uAmbSky", tuple(env["amb_sky"]))
        setv("uAmbGnd", tuple(env["amb_gnd"]))
        setv("uTime", t)
        setv("uFillDir", tuple(float(x) for x in env.get("fill_dir", (0, 0, 1))))
        setv("uFillCol", tuple(float(env.get("fill", 0.0)) * np.asarray(env["sun"])))
        setv("uSoft", float(env.get("soft", 1.3)))

    # ---- tegning ----
    def draw_frame(self, fbo_id: int, size_px, size_logical, model, R, f, right, up, zoom: float, env_name: str,
                   flame_level: float, ground_z: float) -> None:
        ctx = self.ctx
        env = dict(GL_ENVS[env_name])
        if env.get("cam_light"):
            env["light"] = _n(-0.35 * f - 0.55 * right + 0.85 * up)
            env["fill_dir"] = _n(-0.3 * f + 0.9 * right + 0.15 * up)
        t = time.monotonic() - self.t0
        w, h = size_px
        self._targets(w, h)
        vao, svao, tex = self._upload(model)
        r0 = model.radius
        Rm = np.asarray(R, "f4").T.tobytes()
        L = env["light"]
        lr = np.cross(-L, [0, 0, 1.0])
        if np.linalg.norm(lr) < 1e-3:
            lr = np.array([1.0, 0, 0])
        lr /= np.linalg.norm(lr)
        lu = np.cross(lr, -L)
        shadow_E, shadow_Z = 3.4 * r0, 6.0 * r0

        # 1) skyggekart
        self.shadow_fbo.use()
        self.shadow_fbo.clear(depth=1.0)
        ctx.enable_only(moderngl.DEPTH_TEST)
        ps = self.p_shadow
        ps["uLR"].value = tuple(float(x) for x in lr)
        ps["uLU"].value = tuple(float(x) for x in lu)
        ps["uLF"].value = tuple(float(x) for x in -L)
        ps["uLE"].value = shadow_E
        ps["uLZ"].value = shadow_Z
        ps["uR"].write(Rm)
        ps["uScl"].value = 1.0
        ps["uOff"].value = (0.0, 0.0, 0.0)
        ctx.viewport = (0, 0, SHADOW_RES, SHADOW_RES)
        svao.render(moderngl.TRIANGLES)
        scn = get_scenery(env["id"]) if env["ground"] else None
        if scn is not None:
            _v, sv2, _t = self._upload(scn)
            ps["uR"].write(np.eye(3, dtype="f4").tobytes())
            ps["uScl"].value = float(r0)
            ps["uOff"].value = (0.0, 0.0, float(ground_z))
            sv2.render(moderngl.TRIANGLES)

        # 2) hovedpass i HDR (MSAA)
        self.msaa.use()
        self.msaa.viewport = (0, 0, w, h)
        ctx.viewport = (0, 0, w, h)
        self.msaa.clear(0.0, 0.0, 0.0, 1.0, depth=1.0)

        def shared(prog):
            self._cam(prog, f, right, up, zoom, size_logical, r0)
            self._env_uniforms(prog, env, t)
            for n, v in (("uLR", lr), ("uLU", lu), ("uLF", -L)):
                if n in prog:
                    prog[n].value = tuple(float(x) for x in v)
            if "uLE" in prog:
                prog["uLE"].value = shadow_E
                prog["uLZ"].value = shadow_Z
            if "uR0" in prog:
                prog["uR0"].value = r0
            if "uGroundZ" in prog:
                prog["uGroundZ"].value = float(ground_z)

        ctx.disable(moderngl.DEPTH_TEST)
        shared(self.p_sky)
        self.vao_sky.render(moderngl.TRIANGLES, vertices=3)

        ctx.enable_only(moderngl.DEPTH_TEST)
        self.shadow_tex.use(1)
        if env["ground"]:
            shared(self.p_ground)
            self.p_ground["uGSize"].value = 300.0 * r0
            self.p_ground["uShadow"].value = 1
            self.vao_ground.render(moderngl.TRIANGLES)
        pm = self.p_model
        shared(pm)
        pm["uR"].write(Rm)
        pm["uShadow"].value = 1
        tex.use(0)
        pm["uTex"].value = 0
        pm["uScl"].value = 1.0
        pm["uOff"].value = (0.0, 0.0, 0.0)
        vao.render(moderngl.TRIANGLES)
        if scn is not None:
            v2, _s2, t2 = self._upload(scn)
            pm["uR"].write(np.eye(3, dtype="f4").tobytes())
            pm["uScl"].value = float(r0)
            pm["uOff"].value = (0.0, 0.0, float(ground_z))
            t2.use(0)
            v2.render(moderngl.TRIANGLES)

        # 3) eksosflamme (additiv)
        if model.flame is not None and flame_level > 0.03:
            noz, direction, length, rad = model.flame
            pf = self.p_flame
            shared(pf)
            pf["uR"].write(Rm)
            pf["uNoz"].value = tuple(float(x) for x in noz)
            pf["uDir"].value = tuple(float(x) for x in direction)
            pf["uLen"].value = float(length * (0.35 + 0.9 * flame_level))
            pf["uRad"].value = float(rad)
            ctx.enable_only(moderngl.DEPTH_TEST | moderngl.BLEND)
            ctx.blend_func = (moderngl.ONE, moderngl.ONE)
            self.msaa.depth_mask = False
            for scale, inten, hot in ((1.0, 0.7 * (0.4 + flame_level), 0.0), (0.45, 1.3, 1.0)):
                pf["uScale"].value = scale
                pf["uInt"].value = inten
                pf["uHot"].value = hot
                self.vao_flame.render(moderngl.TRIANGLES)
            self.msaa.depth_mask = True
            ctx.blend_func = (moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA)

        # 4) løs opp MSAA, bloom
        ctx.copy_framebuffer(self.res_fbo, self.msaa)
        ctx.disable(moderngl.DEPTH_TEST)
        ctx.disable(moderngl.BLEND)
        src = self.res_tex
        for i, (lt, lf, (lw, lh)) in enumerate(self.levels):
            lf.use()
            ctx.viewport = (0, 0, lw, lh)
            src.use(0)
            self.p_down["uTex"].value = 0
            self.p_down["uTexel"].value = (1.0 / src.size[0], 1.0 / src.size[1])
            self.p_down["uThresh"].value = 1.0
            self.p_down["uFirst"].value = 1 if i == 0 else 0
            self.vao_down.render(moderngl.TRIANGLES, vertices=3)
            src = lt
        ctx.enable(moderngl.BLEND)
        ctx.blend_func = (moderngl.ONE, moderngl.ONE)
        for i in range(len(self.levels) - 1, 0, -1):
            lt_src = self.levels[i][0]
            _, lf_dst, (lw, lh) = self.levels[i - 1]
            lf_dst.use()
            ctx.viewport = (0, 0, lw, lh)
            lt_src.use(0)
            self.p_up["uTex"].value = 0
            self.p_up["uTexel"].value = (1.0 / lt_src.size[0], 1.0 / lt_src.size[1])
            self.vao_up.render(moderngl.TRIANGLES, vertices=3)
        ctx.disable(moderngl.BLEND)

        # 5) sammensetting til Qt sin FBO
        out = ctx.detect_framebuffer(fbo_id)
        out.use()
        out.viewport = (0, 0, w, h)
        ctx.viewport = (0, 0, w, h)
        self.res_tex.use(0)
        self.levels[0][0].use(1)
        self.p_comp["uScene"].value = 0
        self.p_comp["uBloom"].value = 1
        self.p_comp["uExposure"].value = 1.0
        self.vao_comp.render(moderngl.TRIANGLES, vertices=3)
        self._restore_qt_state()
