"""Карты Portal (26 шт.): прогулка по уровням + ПОРТАЛЫ. Часть игры «Сквозняк» (пункт меню «Карты Portal»).
Телефон: python ursina_mobile.py run portal_maps.py   |   ПК: python portal_maps.py [карта]
Порядок как в игре: testchmb_a_00 (первая комната) ... testchmb_a_15, escape_*, background*.
Телефон: слева ходьба, справа обзор, A — прыжок, синий/оранжевый кружок — выстрел порталом в центр экрана,
«-»/«+» — карта, «метки» — точки сущностей, «коллиз» — показать коллизию, «сброс» — убрать порталы, «игра» — в «Сквозняк».
ПК: WASD, мышь, пробел, ЛКМ/ПКМ — синий/оранжевый портал, C — убрать порталы, Q/E — карта, F — полёт,
K — метки, L — коллизия, M — в «Сквозняк», Esc — мышь.
Порталы ставятся на поверхности без флага «нельзя порталить» (SURF_NOPORTAL из BSP; если карты конвертированы
старым скриптом — по названию текстуры), вне func_noportal_volume и только если портал целиком помещается на плоскости.
Без lightmap-шейдера (если картинка розовая/чёрная):  PORTAL_LM=0 python ursina_mobile.py run portal_maps.py
Чёткость картинки в порталах: PORTAL_Q=0.5 (быстрее) ... 1.0 (чётче). По умолчанию 0.6.
FPS мало: PORTAL_VIEW=70 (дальность отрисовки, м, по умолчанию 100), PORTAL_PROP=25 (радиус пропсов, по умолчанию 35).
"""
import ctypes as ct
import os
import re
import sys
import time as _time
try:
    import ursina_mobile as um
except ImportError:
    um = None
from panda3d.core import (loadPrcFileData, BitMask32, TextureStage, TexGenAttrib, Texture as PTexture,
                          Point3, Vec3 as PVec3, NodePath, MatrixLens, LMatrix4f, PNMImage, TransparencyAttrib)
loadPrcFileData('', 'textures-power-2 none\nmax-texture-dimension 2048')
from math import sin, cos, radians, degrees, atan2, asin, pi
from ursina import *
from portal_loader import load_portal_map, list_maps, cast, VIEW

TOUCH = bool(um and um.TOUCH)
HERE = os.path.dirname(os.path.abspath(__file__))
LIGHTMAPS = os.environ.get('PORTAL_LM', '1') != '0'
QUALITY = float(os.environ.get('PORTAL_Q', '0.6'))
app = Ursina()
Entity.default_shader = None
if TOUCH:
    window.fullscreen = True
window.color = color.rgb32(20, 22, 26)
for n in ('fps_counter', 'entity_counter', 'collider_counter', 'exit_button', 'cog_button'):
    w = getattr(window, n, None)
    if w:
        w.enabled = False
camera.fov = 90
camera.clip_plane_near = .05
camera.clip_plane_far = VIEW + 30                # дальше VIEW карта всё равно скрыта


def _order(name):                                # testchmb_a_00.. -> escape_* -> background*
    m = re.search(r'(\d+)', name)
    return (0 if name.startswith('testchmb') else 1 if name.startswith('escape') else 2,
            name.rstrip('0123456789_'), int(m.group(1)) if m else 0, name)


MAPS = sorted(list_maps(), key=_order)
RADIUS, EYE, STEP, SPEED, GRAV, JUMP = .35, 1.7, .5, 5.0, 20.0, 7.0
PW, PH, CROSS = 1.6, 2.7, .05                    # размер портала, м; CROSS - на каком расстоянии от плоскости телепорт
SHOT_RANGE = 150.0
COLORS = (color.rgb32(30, 140, 255), color.rgb32(255, 150, 10))
idx = MAPS.index(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1] in MAPS else 0
world = None
pos = Vec3(0, 0, 0)
yaw, pitch, vy, fly, last_touch, markers, colvis = 0.0, 0.0, 0.0, False, None, False, False
hvel, grounded = Vec3(0, 0, 0), False
buttons = []
fps_s, upd_ms, hud_t = 60.0, 0.0, 0.0
DOWN, UP = Vec3(0, -1, 0), Vec3(0, 1, 0)

label = Text('', parent=camera.ui, position=(0, .47), origin=(0, 0), scale=1.1, color=color.white)
hud = Text('', parent=camera.ui, position=(-.88, .46), scale=.8, color=color.rgba32(255, 255, 255, 170))
msg = Text('', parent=camera.ui, position=(0, -.38), origin=(0, 0), scale=1.0, color=color.rgba32(255, 255, 255, 220))
msg_t = 0.0
Entity(parent=camera.ui, model='circle', scale=.008, color=color.rgba32(255, 255, 255, 200))
pad = um.touch_controls() if um else None
if pad:
    pad.base.color = color.rgba32(255, 255, 255, 40)
    pad.knob.color = color.rgba32(255, 255, 255, 130)
    pad.btn.color = color.rgba32(255, 255, 255, 60)
    pad.btn.highlight_color = pad.btn.pressed_color = pad.btn.color


def say(text, sec=1.5):
    global msg_t
    msg.text, msg_t = text, sec


def back_to_game():
    os.execv(sys.executable, [sys.executable, os.path.join(HERE, 'skvoznyak.py')])


def toggle_markers():
    global markers
    markers = not markers
    if world:
        world.show_markers(markers)


def toggle_collision():
    global colvis
    colvis = not colvis
    if world:
        world.show_collision(colvis)


# ───────────────────────────── ПОРТАЛЫ ─────────────────────────────
def oval(inner=0.0, outer=.5, n=48, uvscale=1.0):
    """Диск или кольцо радиусом до .5: при масштабе (ширина, высота) становится овалом."""
    v, t = [], []
    for i in range(n):
        c, sn = cos(2 * pi * i / n), sin(2 * pi * i / n)
        v += [Vec3(c * inner, sn * inner, 0), Vec3(c * outer, sn * outer, 0)]
        k, j = i * 2, (i * 2 + 2) % (n * 2)
        t += [(k, k + 1, j + 1), (k, j + 1, j)]
    return Mesh(vertices=v, triangles=t, uvs=[(p.x * uvscale + .5, p.y * uvscale + .5) for p in v])


def make_tex(kind, c, us):
    """Процедурные текстуры портала: 'ring' - светящееся кольцо с мягким свечением наружу,
    'fill' - плёнка портала без пары. us - масштаб uv (радиус меша .5 -> us*.5 от центра текстуры)."""
    N = 128
    img = PNMImage(N, N, 4)
    for y in range(N):
        for x in range(N):
            r = (((x + .5) / N - .5) ** 2 + ((y + .5) / N - .5) ** 2) ** .5 / us          # радиус в единицах меша
            if kind == 'ring':
                d = abs(r - .5)
                core = max(0.0, 1 - d / .035) ** 1.2
                glow = (max(0.0, 1 - d / .13) ** 2 * .75) if r > .5 else (max(0.0, 1 - d / .07) ** 2 * .45)
                a, t = min(1.0, core + glow), min(1.0, core)
                img.setXelA(x, y, c.r + (1 - c.r) * t * .85, c.g + (1 - c.g) * t * .85, c.b + (1 - c.b) * t * .85, a)
            else:
                a = (.3 + .45 * min(1.0, r / .5) ** 2) if r < .5 else 0.0
                img.setXelA(x, y, c.r * .7, c.g * .7, c.b * .7, a)
    t = PTexture()
    t.load(img)
    t.setWrapU(PTexture.WMClamp)
    t.setWrapV(PTexture.WMClamp)
    return t


RING = [make_tex('ring', COLORS[i], .8) for i in (0, 1)]
FILL = [make_tex('fill', COLORS[i], 1.0) for i in (0, 1)]


class Portal(Entity):
    """Локальные оси: +z - наружу от стены (нормаль), +y - «верх» портала, +x - вбок."""

    def __init__(self, i):
        super().__init__()
        self.i, self.kind = i, 'wall'
        self.vis = Entity(parent=self)               # растёт при открытии
        self.surface = Entity(parent=self.vis, model=oval(), scale=(PW, PH), z=.012, double_sided=True, shader=None)
        self.surface.setShaderOff(1)
        self.surface.hide(BitMask32(0b110))          # камеры порталов саму поверхность не рисуют
        self.ring = Entity(parent=self.vis, model=oval(0, .62, 48, .8), scale=(PW, PH), z=.02, double_sided=True,
                           shader=None, color=color.white)
        self.ring.setShaderOff(1)
        self.ring.setTexture(RING[i], 1)
        self.ring.setTransparency(TransparencyAttrib.MAlpha)
        self.ring.setDepthWrite(False)
        self.enabled = False


portals = [Portal(0), Portal(1)]
base.cam.node().setCameraMask(BitMask32.bit(0))
bufs, cams, texs, flips, base_lens = [], [], [], [], []
for _i in range(2):
    _buf = base.win.makeTextureBuffer(f'p{_i}', max(64, int(base.win.getXSize() * QUALITY)),
                                      max(64, int(base.win.getYSize() * QUALITY)))
    _buf.setSort(-100)
    _buf.setClearColor((0, 0, 0, 1))
    _t = _buf.getTexture()
    _t.setWrapU(PTexture.WMClamp)
    _t.setWrapV(PTexture.WMClamp)
    _flip = Entity().attachNewNode(f'flip{_i}')
    _flip.setH(180)
    _c = base.makeCamera(_buf, lens=base.cam.node().getLens())
    _c.reparentTo(_flip)
    _c.node().setCameraMask(BitMask32.bit(_i + 1))
    bufs.append(_buf)
    cams.append(_c)
    texs.append(_t)
    flips.append(_flip)
    base_lens.append(None)
probe = NodePath('probe')
probe.reparentTo(render)


def linked():
    return portals[0].enabled and portals[1].enabled


def refresh():
    ts = TextureStage.getDefault()
    for i, p in enumerate(portals):
        s, bit = p.surface, BitMask32.bit(i + 1)
        if linked():
            for e in portals:
                e.show(bit)
            portals[1 - i].hide(bit)                 # камера стоит за выходным порталом: его самого не рисуем
            flips[i].reparentTo(portals[1 - i])
            flips[i].setPos(0, 0, 0)
            s.color = color.white
            s.setTransparency(TransparencyAttrib.MNone)
            s.setTexture(texs[i], 1)
            s.setTexGen(ts, TexGenAttrib.MWorldPosition)
            s.setTexProjector(ts, render, base.cam)
        else:
            s.clearTexGen()
            s.clearProjectTexture(ts)
            s.color = color.white
            s.setTexture(FILL[i], 1)                                              # портал без пары: цветная плёнка
            s.setTransparency(TransparencyAttrib.MAlpha)
            s.setDepthWrite(False)
            bufs[i].setActive(False)


def clear_portals():
    for p in portals:
        p.enabled = False
    refresh()


def _inverse4(m):
    n = 4
    a = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(m)]
    for i in range(n):
        piv = max(range(i, n), key=lambda r: abs(a[r][i]))
        a[i], a[piv] = a[piv], a[i]
        d = a[i][i]
        if abs(d) < 1e-12:
            return None
        a[i] = [x / d for x in a[i]]
        for r in range(n):
            if r != i:
                f = a[r][i]
                a[r] = [x - f * y for x, y in zip(a[r], a[i])]
    return [row[n:] for row in a]


def oblique_lens(cam, lens, point, normal):
    """Копия lens, у которой ближняя плоскость = плоскость (point, normal): остаётся то, что со стороны normal
    (метод Lengyel). Так камера за стеной выходного портала не видит ни саму стену, ни соседние комнаты."""
    P = lens.getProjectionMat()
    Mc = [[P.getCell(c, r) for c in range(4)] for r in range(4)]
    pc = cam.getRelativePoint(render, Point3(*point))
    nc = cam.getRelativeVector(render, PVec3(*normal))
    C = [nc[0], nc[1], nc[2], -(nc[0] * pc[0] + nc[1] * pc[1] + nc[2] * pc[2])]
    if C[3] > -.02:                                  # камера у самой плоскости или перед ней - обычный объектив
        return None
    Mi = _inverse4(Mc)
    if Mi is None:
        return None
    sg = lambda x: (x > 0) - (x < 0)
    q = [sg(C[0]), sg(C[1]), 1.0, 1.0]
    Q = [sum(Mi[r][c] * q[c] for c in range(4)) for r in range(4)]
    den = sum(C[i] * Q[i] for i in range(4))
    if abs(den) < 1e-9:
        return None
    k = 2 * sum(Mc[3][i] * Q[i] for i in range(4)) / den
    Mc[2] = [k * C[i] - Mc[3][i] for i in range(4)]
    P2 = LMatrix4f()
    for r in range(4):
        for c in range(4):
            P2.setCell(c, r, Mc[r][c])
    ml = MatrixLens()
    ml.setUserMat(P2)
    return ml


def seen(p):
    v = p.getPos(render) - camera.world_position
    d = v.length()
    return d < 3.5 or v.normalized().dot(camera.forward) > .3


def update_cams():
    lk = linked()
    for i in (0, 1):
        on = lk and seen(portals[i])
        bufs[i].setActive(bool(on))
        if not on:
            continue
        out = portals[1 - i]
        cams[i].setPos(base.cam.getPos(portals[i]))
        cams[i].setQuat(base.cam.getQuat(portals[i]))
        lens = base.cam.node().getLens().makeCopy()
        lens.setNearFar(.05, 150)
        cams[i].node().setLens(lens)
        try:
            nrm = render.getRelativeVector(out, PVec3(0, 0, 1))
            ob = oblique_lens(cams[i], lens, out.getPos(render) + nrm * .04, nrm)    # +4 см: сама стена тоже отсекается
        except Exception:
            ob = None
        if ob is not None:
            cams[i].node().setLens(ob)


def in_hole(point, normal, pad=.15):
    """Лежит ли точка поверхности (и её нормаль) в проёме открытого портала - стена там проходима."""
    if not linked():
        return False
    for p in portals:
        loc = p.getRelativePoint(render, Point3(*point))
        if abs(loc.z) < .15 and (loc.x / (PW / 2 + pad)) ** 2 + (loc.y / (PH / 2 + pad)) ** 2 < 1:
            nl = p.getRelativeVector(render, PVec3(*normal))
            if abs(nl.z) > .7:
                return True
    return False


def cast_w(o, d, dist):
    """cast по карте, но проёмы порталов проходимы."""
    h = cast(world, o, d, dist)
    return None if h and in_hole(h.point, h.normal) else h


def basis(n, up):
    probe.setPos(0, 0, 0)
    probe.lookAt(Point3(*n), PVec3(*up))
    r = render.getRelativeVector(probe, PVec3(1, 0, 0))
    u = render.getRelativeVector(probe, PVec3(0, 1, 0))
    return Vec3(r[0], r[1], r[2]), Vec3(u[0], u[1], u[2])


def shot_ray(o, d, dist):
    """Дальний луч: коллизия строится только рядом с игроком, поэтому достраиваем её вдоль луча кусками.
    Сквозь решётки луч летит дальше (как в Portal): портал ложится на то, что за ними."""
    base, left = Vec3(o[0], o[1], o[2]), dist
    for _ in range(6):
        t, h = 0.0, None
        while t < left:
            t2 = min(left, t + 12.0)
            world.ensure_segment(base, d, t, t2)
            h = cast(world, base, d, t2)
            if h:
                break
            t = t2
        if not h:
            return None
        if h.grate:
            step = h.distance + .03
            base, left = base + d * step, left - step
            if left <= 0:
                return None
            continue
        h.distance += (base - Vec3(o[0], o[1], o[2])).length()
        return h
    return None


OFFSETS = sorted([(0.0, 0.0)] + [(r * cos(radians(a)), r * sin(radians(a)))
                                 for r in (.25, .5, .8, 1.1, 1.45) for a in range(0, 360, 45)],
                 key=lambda o: o[0] ** 2 + o[1] ** 2)
GRID = [(u, v) for u in (-.7, 0, .7) for v in (-.7, -.35, 0, .35, .7)]


def fits(i, c, n, right, up):
    """Помещается ли портал с центром c на плоскую портальную поверхность с нормалью n."""
    other = portals[1 - i]
    if other.enabled:
        loc = other.getRelativePoint(render, Point3(*c))
        if abs(loc.z) < .3 and abs(loc.x) < PW * .95 and abs(loc.y) < PH * .95:
            return False
    pts = [c + right * (u * PW / 2) + up * (v * PH / 2) for u, v in GRID]
    for lo, hi in world.noportal_volumes:
        for p in pts:
            if all(lo[k] - .1 <= p[k] <= hi[k] + .1 for k in range(3)):
                return False
    for p in pts:
        h = cast(world, p + n * .2, -n, .45)
        if not h or h.noportal or h.grate or abs(h.normal.dot(n)) < .97 or abs(h.distance - .2) > .09:
            return False
    return True


def place(i, c, n, up):
    p = portals[i]
    p.enabled = True
    p.setPos(*c)
    p.lookAt(Point3(*(c + n)), PVec3(*up))
    p.kind = 'floor' if n.y > .7 else 'ceil' if n.y < -.7 else 'wall'
    p.vis.scale = .1
    refresh()


def shoot(i):
    if not world:
        return
    o, d = camera.world_position, camera.forward
    h = shot_ray(o, d, SHOT_RANGE)
    if not h:
        return say('мимо')
    n = Vec3(h.normal.x, h.normal.y, h.normal.z).normalized()
    if n.dot(d) > 0:
        n = -n
    if h.noportal:
        return say('на эту поверхность порталы не ставятся')
    world.ensure_around(h.point, 3.0)
    if abs(n.y) < .7:
        up = UP
    else:                                            # пол/потолок: верх портала смотрит от игрока
        up = Vec3(d.x, 0, d.z)
        up = up.normalized() if up.length() > .05 else Vec3(0, 0, 1)
    up = (up - n * up.dot(n)).normalized()
    right, up = basis(n, up)
    for du, dv in OFFSETS:
        c = h.point + right * du + up * dv
        if fits(i, c, n, right, up):
            return place(i, c, n, up)
    say('сюда портал не помещается')


def ref_point(p, at):
    """Точка тела, которая «пересекает» портал: у пола - ступни, у потолка - глаза, у стены - середина тела."""
    return at + Vec3(0, .05 if p.kind == 'floor' else EYE - .05 if p.kind == 'ceil' else .9, 0)


def map_vec(src, dst, v):
    lv = src.getRelativeVector(render, PVec3(v[0], v[1], v[2]))
    o = render.getRelativeVector(dst, PVec3(-lv[0], lv[1], -lv[2]))
    return Vec3(o[0], o[1], o[2])


def try_teleport(old):
    """Если опорная точка тела пересекла плоскость портала внутри проёма - переносим к другому порталу."""
    global pos, vy, hvel, yaw, pitch, grounded
    if not linked():
        return False
    for src, dst in ((portals[0], portals[1]), (portals[1], portals[0])):
        lo = src.getRelativePoint(render, Point3(*ref_point(src, old)))
        ln = src.getRelativePoint(render, Point3(*ref_point(src, pos)))
        if not (lo.z >= CROSS - 1e-4 and -.8 < ln.z < CROSS):
            continue
        if (ln.x / (PW / 2 - .1)) ** 2 + (ln.y / (PH / 2 - .1)) ** 2 >= 1:
            continue
        out = render.getRelativePoint(dst, Point3(-ln.x, ln.y, CROSS * 2 - ln.z))
        v = map_vec(src, dst, Vec3(hvel.x, vy, hvel.z))
        nd = render.getRelativeVector(dst, PVec3(0, 0, 1))
        nd = Vec3(nd[0], nd[1], nd[2])
        gap = v.dot(nd)
        if gap < 2.5:                                # чтобы не застрять у выхода: минимум 2.5 м/с наружу
            v += nd * (2.5 - gap)
        f = map_vec(src, dst, camera.forward)
        pos = Vec3(out[0], out[1], out[2]) - Vec3(0, ref_point(src, Vec3(0, 0, 0)).y, 0)
        hvel, vy, grounded = Vec3(v.x, 0, v.z), v.y, False
        yaw = degrees(atan2(f.x, f.z))
        pitch = clamp(-degrees(asin(clamp(f.y, -1, 1))), -85, 85)
        world.stream(pos, sync=True)                 # коллизия вокруг выхода готова сразу
        return True
    return False


def system_pair():
    """Портальные пары самой карты (prop_portal ...blue.../...red... с одним остальным именем): берём ближайшую к старту."""
    pairs = {}
    for e in world.by_class.get('prop_portal', []):
        m = re.match(r'(.*?)(blue|red)(.*)$', (e.get('targetname') or '').lower())
        if m and e.get('pos'):
            pairs.setdefault(m.group(1) + m.group(3), {})[0 if m.group(2) == 'blue' else 1] = e
    sp = Vec3(*world.spawn) if hasattr(world, 'spawn') else pos
    best = None
    for pr in pairs.values():
        if 0 in pr and 1 in pr:
            d = (Vec3(*pr[0]['pos']) - sp).length()
            if d < 40 and (best is None or d < best[0]):
                best = (d, pr)
    return best[1] if best else None


def open_system_portals(map_idx):
    """Скриптовые порталы карты (в Portal их открывают логикой): ставим сами, через секунду после загрузки."""
    if map_idx != idx or not world:
        return
    pr = system_pair()
    if not pr:
        return
    for i in (0, 1):
        e = pr[i]
        h = Entity(rotation=tuple(e.get('rot') or (0, 0, 0)))
        n, up = Vec3(*h.forward), Vec3(*h.up)
        destroy(h)
        place(i, Vec3(*e['pos']), n.normalized(), up.normalized())


def load(i):
    global idx, world, pos, vy, yaw, pitch, hvel, grounded
    idx = i % len(MAPS)
    clear_portals()
    if world:
        destroy(world)
        world = None
    world, sp = load_portal_map(MAPS[idx], lightmaps=LIGHTMAPS)
    pos, vy, yaw, pitch, hvel, grounded = Vec3(*sp), 0.0, 0.0, 0.0, Vec3(0, 0, 0), False
    h = cast(world, pos + Vec3(0, .5, 0), DOWN, 3)
    if h:                                        # иначе (лифт без пола) — падаем на пол комнаты
        pos = Vec3(pos.x, h.point.y, pos.z)
    if markers:
        world.show_markers(True)
    if colvis:
        world.show_collision(True)
    world.spawn = sp
    label.text = f'{MAPS[idx]}  ({idx + 1}/{len(MAPS)})'
    invoke(open_system_portals, idx, delay=1.0)


def step_map(d):
    label.text = 'загрузка...'
    invoke(load, idx + d, delay=.1)              # даём кадр, чтобы показать надпись


if TOUCH:
    for text, x, y, fn in (('-', -.38, .43, lambda: step_map(-1)), ('+', .38, .43, lambda: step_map(1)),
                           ('игра', 0, .35, back_to_game), ('метки', 0, .27, toggle_markers),
                           ('коллиз', 0, .19, toggle_collision), ('сброс', 0, .11, clear_portals)):
        b = Button(text=text, x=x, y=y, scale=(.09, .07) if len(text) == 1 else (.14, .06),
                   color=color.rgba32(255, 255, 255, 60))
        b.on_click = fn
        buttons.append(b)
    for k in (0, 1):                             # выстрелы порталом: справа, над кнопкой прыжка
        b = Button(text='', scale=.11, color=COLORS[k], model='circle')
        b.on_click = (lambda kk: lambda: shoot(kk))(k)
        b.off_y = (.02, -.1)[k]
        buttons.append(b)
else:
    mouse.locked = True


def layout():                                    # кнопки выстрела прижаты к правому краю при любой ширине
    right = window.aspect_ratio / 2
    for b in buttons:
        if hasattr(b, 'off_y'):
            b.x, b.y = right - .1, b.off_y


# ── мультитач: касания XInput2 напрямую из libXi (как в «Сквозняке»), нужен режим Direct touch в Termux:X11 ──
class XIEventMask(ct.Structure):
    _fields_ = [('deviceid', ct.c_int), ('mask_len', ct.c_int), ('mask', ct.POINTER(ct.c_ubyte))]


class XCookie(ct.Structure):
    _fields_ = [('type', ct.c_int), ('serial', ct.c_ulong), ('send_event', ct.c_int), ('display', ct.c_void_p),
                ('extension', ct.c_int), ('evtype', ct.c_int), ('cookie', ct.c_uint), ('data', ct.c_void_p)]


class XITouch(ct.Structure):
    _fields_ = [(n, t) for n, t in (
        ('type', ct.c_int), ('serial', ct.c_ulong), ('send_event', ct.c_int), ('display', ct.c_void_p),
        ('extension', ct.c_int), ('evtype', ct.c_int), ('time', ct.c_ulong), ('deviceid', ct.c_int),
        ('sourceid', ct.c_int), ('detail', ct.c_int), ('root', ct.c_ulong), ('event', ct.c_ulong),
        ('child', ct.c_ulong), ('root_x', ct.c_double), ('root_y', ct.c_double),
        ('event_x', ct.c_double), ('event_y', ct.c_double))]


class Multitouch:
    def __init__(self):
        x = self.x = ct.CDLL('libX11.so.6')
        xi = ct.CDLL('libXi.so.6')
        x.XOpenDisplay.restype = ct.c_void_p
        x.XOpenDisplay.argtypes = [ct.c_char_p]
        x.XPending.argtypes = x.XFlush.argtypes = [ct.c_void_p]
        x.XNextEvent.argtypes = x.XGetEventData.argtypes = x.XFreeEventData.argtypes = [ct.c_void_p, ct.c_void_p]
        x.XQueryExtension.argtypes = [ct.c_void_p, ct.c_char_p] + [ct.POINTER(ct.c_int)] * 3
        xi.XIQueryVersion.argtypes = [ct.c_void_p] + [ct.POINTER(ct.c_int)] * 2
        xi.XISelectEvents.argtypes = [ct.c_void_p, ct.c_ulong, ct.c_void_p, ct.c_int]
        self.d = x.XOpenDisplay(None)
        op, a, b = ct.c_int(), ct.c_int(), ct.c_int()
        major, minor = ct.c_int(2), ct.c_int(2)
        if not (self.d and x.XQueryExtension(self.d, b'XInputExtension', op, a, b)
                and xi.XIQueryVersion(self.d, major, minor) == 0 and (major.value, minor.value) >= (2, 2)):
            raise OSError('нет XInput 2.2')
        self.opcode = op.value
        bits = (ct.c_ubyte * 4)()
        for ev in (18, 19, 20):                       # TouchBegin, TouchUpdate, TouchEnd
            bits[ev >> 3] |= 1 << (ev & 7)
        mask = XIEventMask(1, len(bits), bits)
        xi.XISelectEvents(self.d, base.win.getWindowHandle().getIntHandle(), ct.byref(mask), 1)
        x.XFlush(self.d)

    def poll(self):
        out, ev = [], (ct.c_long * 24)()
        while self.x.XPending(self.d):
            self.x.XNextEvent(self.d, ev)
            cookie = ct.cast(ev, ct.POINTER(XCookie)).contents
            if cookie.type == 35 and cookie.extension == self.opcode and self.x.XGetEventData(self.d, ev):
                e = ct.cast(cookie.data, ct.POINTER(XITouch)).contents
                out.append((cookie.evtype, e.detail, e.event_x, e.event_y))
                self.x.XFreeEventData(self.d, ev)
        return out


fingers, multi, multi_used = {}, None, False


def touch_event(kind, ident, x, y):
    global multi_used, yaw, pitch
    if not multi_used:
        multi_used = True
        if pad:
            pad.ignore = True                         # старый однопальцевый джойстик выключается
    if kind == 18:                                    # палец коснулся
        hit = None
        for b in [*buttons, *([pad.btn] if pad else [])]:
            if abs(x - b.x) < b.scale_x / 2 + .01 and abs(y - b.y) < b.scale_y / 2 + .01:
                hit = b
                break
        role = 'jump' if pad and hit == pad.btn else 'button' if hit else 'move' if x < 0 else 'look'
        fingers[ident] = [role, x, y]
        if role == 'button':
            hit.on_click()
    elif ident in fingers:
        role, lx, ly = fingers[ident]
        if kind == 20:
            del fingers[ident]
            return
        if role == 'look':
            yaw += (x - lx) * 150
            pitch = clamp(pitch - (y - ly) * 150, -85, 85)
        fingers[ident] = [role, x, y]


def poll_touch():
    for kind, ident, ex, ey in multi.poll():
        w, h = base.win.getXSize(), base.win.getYSize()
        touch_event(kind, ident, (ex / w - .5) * window.aspect_ratio, .5 - ey / h)
    if not multi_used:
        return
    for k in ('w', 'a', 's', 'd', 'space'):
        held_keys[k] = 0
    if pad:
        pad.knob.position = pad.base.position
    for role, x, y in fingers.values():
        if role == 'jump':
            held_keys['space'] = 1
        elif role == 'move' and pad:
            off = Vec2(x - pad.base.x, y - pad.base.y)
            if off.length() > .1:
                off = off.normalized() * .1
            pad.knob.position = (pad.base.x + off.x, pad.base.y + off.y)
            held_keys['w'], held_keys['s'] = int(off.y > .03), int(off.y < -.03)
            held_keys['d'], held_keys['a'] = int(off.x > .03), int(off.x < -.03)


def look():
    global yaw, pitch, last_touch
    if multi_used:
        return
    if not TOUCH:
        yaw += mouse.velocity[0] * 40
        pitch -= mouse.velocity[1] * 40
    else:
        busy = (pad and pad.btn.hovered) or any(b.hovered for b in buttons)
        drag = mouse.left and mouse.x > 0 and not busy
        if drag and last_touch is not None:
            yaw += (mouse.x - last_touch[0]) * 150
            pitch -= (mouse.y - last_touch[1]) * 150
        last_touch = (mouse.x, mouse.y) if drag else None
    pitch = clamp(pitch, -85, 85)


def update():
    global pos, vy, hvel, grounded, fps_s, upd_ms, hud_t, msg_t
    t0 = _time.perf_counter()
    layout()
    if multi:
        poll_touch()
    if not world:
        return
    dt = min(time.dt, .05)
    if msg_t > 0:
        msg_t -= dt
        if msg_t <= 0:
            msg.text = ''
    for p in portals:
        if p.enabled:
            p.vis.scale = lerp(p.vis.scale, Vec3(1, 1, 1), min(1, dt * 12))
    look()
    f = held_keys['w'] - held_keys['s']
    r = held_keys['d'] - held_keys['a']
    a = radians(yaw)
    wish = Vec3(sin(a) * f + cos(a) * r, 0, cos(a) * f - sin(a) * r)
    wish = wish.normalized() if wish.length() > 0 else Vec3(0, 0, 0)
    sp = SPEED * (3 if fly else 1)
    world.stream(pos)                            # чанки: видимость + коллизия рядом с игроком
    world.tick(pos, dt)                          # двери

    old = Vec3(pos.x, pos.y, pos.z)
    if fly:
        up = held_keys['space'] - held_keys['left shift']
        pos += wish * sp * dt + Vec3(0, up * sp * dt, 0)
    else:
        if grounded:                             # на земле скорость задаёт ввод, в воздухе импульс сохраняется
            hvel = wish * SPEED
        else:
            speed = hvel.length()
            if wish.length() > 0:
                hvel += wish * 14 * dt
                if hvel.length() > max(speed, SPEED):
                    hvel = hvel.normalized() * max(speed, SPEED)
            elif speed <= SPEED:
                hvel *= max(0, 1 - 6 * dt)
        move = hvel * dt
        if move.length() > 0:                    # стены: 4 высоты × 3 направления, короткие отрезки
            d0 = move.normalized()
            for hgt in (STEP + .1, 1.0, 1.35, EYE - .1):
                o = pos + Vec3(0, hgt, 0)
                for ang in (0, 40, -40):
                    c, s_ = cos(radians(ang)), sin(radians(ang))
                    d = Vec3(d0.x * c - d0.z * s_, 0, d0.x * s_ + d0.z * c)
                    h = cast_w(o, d, RADIUS + move.length())
                    if h:
                        n = Vec3(h.normal.x, 0, h.normal.z)
                        if n.length() > .01:
                            n = n.normalized()
                            move -= n * move.dot(n)       # скольжение вдоль стены
                            hvel -= n * hvel.dot(n) if hvel.dot(n) < 0 else Vec3(0, 0, 0)
            pos += move
        on_ground = False                        # пол
        h = cast_w(pos + Vec3(0, STEP + .3, 0), DOWN, STEP + .3 + max(.05, -vy * dt) + .05)
        if h and vy <= 0:
            pos = Vec3(pos.x, h.point.y, pos.z)
            vy, on_ground = 0.0, True
        if on_ground and held_keys['space']:
            vy = JUMP
            on_ground = False
        if not on_ground:
            vy = max(vy - GRAV * dt, -40)
            if vy > 0 and cast_w(pos + Vec3(0, EYE, 0), UP, vy * dt + .2):
                vy = 0
            pos += Vec3(0, vy * dt, 0)
        grounded = on_ground
        if try_teleport(old):
            pass
        if pos.y < -500:
            load(idx)
    camera.position = pos + Vec3(0, EYE, 0)
    camera.rotation = (pitch, yaw, 0)
    close = linked() and any((p.getPos(render) - camera.world_position).length() < 1.5 for p in portals)
    camera.clip_plane_near = .015 if close else .05
    update_cams()

    upd_ms += (((_time.perf_counter() - t0) * 1000) - upd_ms) * .1      # статистика: fps / время update / чанки
    fps_s += ((1 / max(time.dt, 1e-4)) - fps_s) * .05
    hud_t += time.dt
    if hud_t > .5:
        hud_t = 0
        shown = sum(c.shown for c in world.chunks)
        props = f'  пропсы {sum(p.shown for p in world.props)}/{len(world.props)}' if world.props else ''
        hud.text = (f'{fps_s:.0f} fps  upd {upd_ms:.1f} мс  чанки {shown}/{len(world.chunks)}  '
                    f'кол {len(world.col_nodes)}{props}')


def input(key):
    global fly, vy
    if key == 'q':
        step_map(-1)
    elif key == 'e':
        step_map(1)
    elif key == 'f':
        fly, vy = not fly, 0.0
    elif key == 'k':
        toggle_markers()
    elif key == 'l':
        toggle_collision()
    elif key == 'c':
        clear_portals()
    elif key == 'm':
        back_to_game()
    elif key == 'left mouse down' and not TOUCH:
        shoot(0)
    elif key == 'right mouse down' and not TOUCH:
        shoot(1)
    elif key == 'escape' and not TOUCH:
        mouse.locked = not mouse.locked


load(idx)
if TOUCH:
    try:
        multi = Multitouch()
    except Exception as e:
        print('мультитач недоступен:', e)
app.run()
