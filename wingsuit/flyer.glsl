// The Wingsuit flyer in 3D. One model draws both the app icon and the live character.
// Object space: nose +y, wings along x, +z toward the viewer.
uniform vec2 res, shift;  // shift moves the flyer off the centre of a wide picture
uniform float time, zoom, flap, wind, look, outline, tile;
uniform vec3 turn;       // roll, pitch, heading in radians
uniform vec3 glow;       // the colour of the light inside the suit
uniform float cells[5];  // how lit each cell is, from the spine to the wing tip
uniform float puff[5];   // how inflated each cell is
out vec4 frag;

vec3 lin(float r, float g, float b) { return pow(vec3(r, g, b), vec3(2.2)); }  // colours are written as seen on screen
mat2 rot(float a) { float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }
float smax(float a, float b, float k) { float h = max(k - abs(a - b), 0.0) / k; return max(a, b) + h * h * k * 0.25; }
float smin(float a, float b, float k) { return -smax(-a, -b, k); }

float segment(vec2 p, vec2 a, vec2 b, float ra, float rb) {
    vec2 w = p - a, e = b - a;
    float h = clamp(dot(w, e) / dot(e, e), 0.0, 1.0);
    return length(w - e * h) - mix(ra, rb, h);
}
float triangle(vec2 p, vec2 a, vec2 b, vec2 c) {
    vec2 e0 = b - a, e1 = c - b, e2 = a - c, v0 = p - a, v1 = p - b, v2 = p - c;
    vec2 q0 = v0 - e0 * clamp(dot(v0, e0) / dot(e0, e0), 0.0, 1.0);
    vec2 q1 = v1 - e1 * clamp(dot(v1, e1) / dot(e1, e1), 0.0, 1.0);
    vec2 q2 = v2 - e2 * clamp(dot(v2, e2) / dot(e2, e2), 0.0, 1.0);
    float s = sign(e0.x * e2.y - e0.y * e2.x);
    vec2 d = min(min(vec2(dot(q0, q0), s * (v0.x * e0.y - v0.y * e0.x)), vec2(dot(q1, q1), s * (v1.x * e1.y - v1.y * e1.x))),
                 vec2(dot(q2, q2), s * (v2.x * e2.y - v2.y * e2.x)));
    return -sqrt(d.x) * sign(d.y);
}

// The outline: swept wings and a split tail. From a distance it is also a mouse pointer.
float outlineOf(vec2 p) {
    float wing = triangle(p, vec2(0.15, 0.415), vec2(1.04, -0.31), vec2(0.0, -0.22)) - 0.055;
    float body = segment(p, vec2(0.0, 0.31), vec2(0.0, -0.30), 0.19, 0.20);
    float tail = triangle(p, vec2(0.0, 0.10), vec2(0.335, -0.80), vec2(-0.06, -0.655)) - 0.060;
    return smin(smin(wing, body, 0.12), tail, 0.30);
}

// Cells start narrow at the shoulders and fan out toward the trailing edge.
float cellAt(vec2 p) { return p.x / (0.150 + 0.085 * smoothstep(0.5, -0.8, p.y)); }

float at(float a[5], float x) {
    float f = clamp(x, 0.0, 4.0);
    int i = int(f);
    return mix(a[i], a[min(i + 1, 4)], smoothstep(0.0, 1.0, f - float(i)));
}

vec3 bend(vec3 p) {
    float x = abs(p.x);
    p.z += flap * x * x - 0.10 * x * x;
    p.z += wind * 0.05 * sin(p.y * 9.0 + time * 15.0 + x * 4.0) * smoothstep(0.15, 0.95, x - p.y * 0.35);
    return p;
}

float suit(vec3 p) {
    p = bend(p);
    float x = sqrt(p.x * p.x + 0.0004);
    float flat_ = outlineOf(vec2(x, p.y));
    float u = cellAt(vec2(x, p.y)), f = abs(fract(u) * 2.0 - 1.0);
    float bulge = sqrt(max(0.0, 1.0 - f * f * 0.96));
    float spine = exp(-x * x * 16.0) * smoothstep(-0.95, 0.1, p.y);
    float thick = 0.045 + 0.042 * bulge * (1.0 + at(puff, u - 0.5)) * smoothstep(0.02, -0.16, flat_) + 0.10 * spine;
    return smax(flat_, abs(p.z) - thick, 0.11);
}

vec3 toHead(vec3 p) { p -= vec3(0.0, 0.645, 0.08); p.xy = rot(look) * p.xy; return p; }
float head(vec3 p) { p = toHead(p); return length(p * vec3(1.0, 0.95, 1.0)) - 0.205; }

vec2 map(vec3 p) {
    float a = suit(p), b = head(p);
    return a < b ? vec2(a, 0.0) : vec2(b, 1.0);
}

vec3 normal(vec3 p) {
    vec2 e = vec2(0.004, -0.004);
    return normalize(e.xyy * map(p + e.xyy).x + e.yyx * map(p + e.yyx).x + e.yxy * map(p + e.yxy).x + e.xxx * map(p + e.xxx).x);
}

// What the glossy parts reflect: a bright sky with a soft box high on the left.
vec3 sky(vec3 d) {
    vec3 c = mix(lin(1.0, 0.62, 0.40), lin(0.45, 0.70, 1.0), smoothstep(-0.5, 0.6, d.y));
    c += vec3(1.0, 0.96, 0.9) * 2.2 * smoothstep(0.72, 0.92, dot(d, normalize(vec3(-0.55, 0.75, 0.55))));
    return c;
}

vec3 tone(vec3 x) { x = max(x, 0.0); x *= x; return sqrt(x / sqrt(1.0 + x * x)); }  // rolls off highlights, keeps colour

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y);
}
float fbm(vec2 p) { float s = 0.0, a = 0.5; for (int i = 0; i < 5; i++) { s += a * noise(p); p = p * 2.03 + 7.1; a *= 0.5; } return s; }

// The icon's background: altitude at the top, first light at the bottom.
vec3 backdrop(vec2 uv) {
    float y = uv.y;
    vec3 c = mix(lin(1.0, 0.62, 0.30), lin(0.98, 0.74, 0.56), smoothstep(-1.05, -0.70, y));
    c = mix(c, lin(0.42, 0.63, 0.90), smoothstep(-0.82, -0.36, y));
    c = mix(c, lin(0.10, 0.36, 0.80), smoothstep(-0.50, 0.12, y));
    c = mix(c, lin(0.035, 0.12, 0.40), smoothstep(-0.10, 0.95, y));
    float sun = length(uv - vec2(-0.55, -0.92));
    c += lin(1.0, 0.66, 0.36) * 0.60 * exp(-sun * sun * 2.6) + lin(1.0, 0.92, 0.75) * 0.8 * exp(-sun * sun * 20.0);
    float cloud = fbm(vec2(uv.x * 1.5 + 3.0, y * 3.6)) + 0.55 * smoothstep(-0.40, -1.1, y);
    vec3 fluff = mix(lin(0.96, 0.62, 0.50), lin(1.0, 0.88, 0.76) * 1.35, smoothstep(0.60, 1.10, cloud));
    return mix(c, fluff, 0.9 * smoothstep(0.58, 0.95, cloud) * smoothstep(-0.34, -0.85, y));
}

vec4 shade(vec2 uv) {
    vec2 q = (uv - shift) / zoom;
    if (tile < 0.5 && dot(q, q) > 1.7) return vec4(0.0);  // nothing reaches this far out
    mat2 A = rot(-turn.z), B = rot(turn.x), C = rot(turn.y);
    vec3 o = vec3(q * 0.80, 5.0), d = normalize(vec3(q * 0.20, -5.0) * vec3(1, 1, 1));
    o.xy = A * o.xy; d.xy = A * d.xy;
    o.yz = C * o.yz; d.yz = C * d.yz;
    o.xz = B * o.xz; d.xz = B * d.xz;
    float t = 3.4, near = 1e3;
    vec2 m = vec2(0.0);
    bool hit = false;
    for (int i = 0; i < 72; i++) {
        m = map(o + d * t);
        near = min(near, m.x);
        if (m.x < 0.0015) { hit = true; break; }
        t += m.x * 0.8;
        if (t > 6.4) break;
    }
    vec4 back = vec4(0.0);
    if (tile > 0.5) back = vec4(backdrop(uv), 1.0);
    if (!hit) {
        // A soft dark edge keeps the flyer readable on any wallpaper.
        float edge = outline * (tile > 0.5 ? 0.62 * smoothstep(0.26, 0.0, near) : smoothstep(0.10, 0.0, near));
        vec3 ink = tile > 0.5 ? lin(0.05, 0.10, 0.34) : vec3(0.015, 0.025, 0.06);
        vec3 bg = mix(back.rgb, ink, edge * edge * 0.9);
        return vec4(tone(bg), max(back.a, edge * edge * 0.9));
    }
    vec3 p = o + d * t, n = normal(p), v = -d;
    // Light stays fixed in the room while the flyer turns.
    vec3 key = normalize(vec3(-0.55, 0.70, 0.75));
    key.xy = A * key.xy; key.yz = C * key.yz; key.xz = B * key.xz;
    vec3 nw = n; nw.xz = nw.xz * B; nw.yz = nw.yz * C; nw.xy = nw.xy * A;
    vec3 vw = v; vw.xz = vw.xz * B; vw.yz = vw.yz * C; vw.xy = vw.xy * A;
    float ndl = dot(n, key), fres = pow(1.0 - max(dot(n, v), 0.0), 3.0);
    float occ = clamp(0.35 + 0.65 * map(p + n * 0.10).x / 0.10, 0.0, 1.0);
    vec3 ref = sky(reflect(-vw, nw)), col;
    float spec = pow(max(dot(n, normalize(key + v)), 0.0), 60.0);
    if (m.y < 0.5) {
        float x = abs(p.x), u = cellAt(vec2(x, p.y)), f = abs(fract(u) * 2.0 - 1.0);
        float lit = at(cells, u - 0.5);
        vec3 base = mix(lin(0.98, 0.27, 0.16), lin(1.0, 0.50, 0.12), smoothstep(-0.80, -0.05, p.y));
        base = mix(base, lin(1.0, 0.74, 0.28), smoothstep(-0.10, 0.50, p.y));
        float wrap = clamp(ndl * 0.65 + 0.35, 0.0, 1.0);
        col = base * (0.30 + 1.05 * wrap) * occ;
        col += base * vec3(1.0, 0.45, 0.2) * 0.22 * (1.0 - abs(ndl));   // light soaking through fabric
        float core = pow(1.0 - f, 0.8) * smoothstep(0.03, -0.14, outlineOf(vec2(x, p.y)));
        lit = clamp(lit, 0.0, 1.0);
        col = mix(col, glow * (0.80 + 0.90 * core), lit * (0.25 + 0.75 * core));
        col *= 1.0 - 0.45 * smoothstep(0.80, 1.0, f) * (1.0 - 0.6 * lit);  // seams
        col += (ref * (0.05 + 0.45 * fres) + spec * 0.55) * (1.0 - 0.6 * lit);
    } else {
        vec3 h = toHead(p) / 0.205;
        // One dark visor wrapped right around, so it reads as a helmet and never as an eye.
        float bow = h.y - 0.16 + 0.20 * h.x * h.x;
        float visor = smoothstep(0.035, -0.035, abs(bow) - 0.43 + 0.10 * h.x * h.x) * smoothstep(-0.35, -0.15, h.z);
        vec3 shell = vec3(1.0, 0.93, 0.84) * (0.30 + 0.85 * clamp(ndl * 0.7 + 0.3, 0.0, 1.0)) * occ;
        vec3 glass = lin(0.07, 0.10, 0.22) + ref * (0.10 + 0.6 * fres) + lin(1.0, 0.45, 0.15) * 0.30 * smoothstep(-0.10, -0.42, bow) + glow * 0.05 * cells[0];
        col = mix(shell + ref * (0.05 + 0.3 * fres), glass, visor) + spec * 0.8;
    }
    return vec4(tone(col), 1.0);
}

void main() {
    vec4 sum = vec4(0.0);
    for (int i = 0; i < 4; i++) {  // four samples a pixel for clean edges
        vec2 j = vec2(float(i & 1), float(i >> 1)) * 0.5 - 0.25;
        vec4 c = shade(((gl_FragCoord.xy + j) * 2.0 - res) / res.y);
        c.rgb = pow(c.rgb, vec3(1.0 / 2.2));
        sum += vec4(c.rgb * c.a, c.a);
    }
    frag = sum * 0.25;
}
