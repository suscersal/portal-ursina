"""Мини-Portal на Ursina: вид сквозь порталы и переход через них.
Телефон: python ursina_mobile.py run portal.py   |   ПК: python portal.py
Управление: левая половина экрана — ходьба, правая — обзор, A — прыжок.
"""
try:
    import ursina_mobile as um
except ImportError:
    um = None

from panda3d.core import (loadPrcFileData, BitMask32, TextureStage, TexGenAttrib, Texture as PTexture,
                          Plane as CutPlane, PlaneNode, Point3, Vec3 as PVec3, NodePath, ClipPlaneAttrib, RenderState)
loadPrcFileData('', 'textures-power-2 none')

from math import sin, cos, radians
from ursina import *

TOUCH = bool(um and um.TOUCH)

app = Ursina()
Entity.default_shader = None          # без шейдеров: иначе не работает плоскость отсечения
window.color = color.black

ROOM, HEIGHT = 10, 6                  # половина ширины комнаты и высота стен
PW, PH = 2.4, 3.6                     # размер портала
EYE, RADIUS, CROSS = 1.7, .3, .06


def box(pos, scale, rgb):
    return Entity(model='cube', position=pos, scale=scale, color=color.rgb32(*rgb))


# ── комната ──
for x in range(-ROOM, ROOM, 2):
    for z in range(-ROOM, ROOM, 2):
        c = 90 if (x + z) % 4 == 0 else 120
        box((x + 1, -.5, z + 1), (2, 1, 2), (c, c, c))
box((0, HEIGHT / 2,  ROOM + .5), (ROOM * 2, HEIGHT, 1), (200, 190, 170))
box((0, HEIGHT / 2, -ROOM - .5), (ROOM * 2, HEIGHT, 1), (170, 190, 200))
box(( ROOM + .5, HEIGHT / 2, 0), (1, HEIGHT, ROOM * 2), (180, 200, 170))
box((-ROOM - .5, HEIGHT / 2, 0), (1, HEIGHT, ROOM * 2), (200, 170, 190))
# ориентиры, чтобы было видно, куда смотрит портал
box((4, 1, 4), (2, 2, 2), (220, 60, 60))
box((-5, .5, 3), (1, 1, 1), (60, 200, 90))
box((3, 2, -5), (1, 4, 1), (230, 200, 50))


class Portal(Entity):
    def __init__(self, position, rotation_y, rgb):
        super().__init__(position=position, rotation_y=rotation_y)    # локальная +Z смотрит из стены
        t, col = .12, color.rgb32(*rgb)
        for p, s in (((0, PH / 2 + t / 2), (PW + t * 2, t)), ((0, -PH / 2 + t / 2), (PW, t)),
                     ((-PW / 2 - t / 2, 0), (t, PH)), ((PW / 2 + t / 2, 0), (t, PH))):
            Entity(parent=self, model='cube', position=(p[0], p[1], .02), scale=(s[0], s[1], .03), color=col)
        self.surface = Entity(parent=self, model='quad', scale=(PW, PH), z=.01, double_sided=True)


#            позиция (на стене, низ на полу)     поворот   цвет
blue = Portal((-4, PH / 2, -ROOM + .01), 0, (40, 130, 255))
orange = Portal((ROOM - .01, PH / 2, 2), -90, (255, 140, 20))
PORTALS = ((blue, orange), (orange, blue))


# ── рендер вида сквозь порталы ──
base.cam.node().setCameraMask(BitMask32.bit(0))
camera.fov = 90
camera.clip_plane_near = .02

views = []
for i, (src, dst) in enumerate(PORTALS):
    buf = base.win.makeTextureBuffer(f'portal{i}', int(base.win.getXSize() * .75), int(base.win.getYSize() * .75))
    buf.setSort(-100)
    buf.setClearColor((0, 0, 0, 1))
    tex = buf.getTexture()
    tex.setWrapU(PTexture.WMClamp)
    tex.setWrapV(PTexture.WMClamp)

    flip = dst.attachNewNode(f'flip{i}')              # разворот на 180°: вошёл спереди — вышел спереди
    flip.setH(180)
    cam = base.makeCamera(buf, lens=base.cam.node().getLens())
    cam.reparentTo(flip)
    cam.node().setCameraMask(BitMask32.bit(1))

    plane = dst.attachNewNode(PlaneNode(f'clip{i}', CutPlane(PVec3(0, 0, 1), Point3(0, 0, .05))))
    cam.node().setInitialState(RenderState.make(ClipPlaneAttrib.make().addOnPlane(plane)))

    s = src.surface
    s.hide(BitMask32.bit(1))                          # без рекурсии портал в портале
    s.setShaderOff(1)
    ts = TextureStage.getDefault()
    s.setTexture(tex, 1)
    s.setTexGen(ts, TexGenAttrib.MWorldPosition)      # проекция картинки по экранным координатам
    s.setTexProjector(ts, render, base.cam)
    views.append((src, cam))


# ── игрок ──
pos = Vec3(0, 0, -2)
yaw, pitch, vy = 180.0, 0.0, 0.0
last_touch = None
pad = um.touch_controls() if um else None
if pad:                                               # полупрозрачные кнопки (на новом Ursina они сплошь белые)
    pad.base.color = color.rgba32(255, 255, 255, 40)
    pad.knob.color = color.rgba32(255, 255, 255, 130)
    pad.btn.color = color.rgba32(255, 255, 255, 60)
    pad.btn.highlight_color = pad.btn.color
    pad.btn.pressed_color = color.rgba32(255, 255, 255, 120)
if not TOUCH:
    mouse.locked = True


def place_camera():
    camera.position = pos + Vec3(0, EYE, 0)
    camera.rotation = (pitch, yaw, 0)
    for src, cam in views:                            # камера портала = камера игрока относительно входа
        cam.setPos(base.cam.getPos(src))
        cam.setQuat(base.cam.getQuat(src))


def opening(p, at):
    """Игрок напротив проёма портала p?"""
    loc = p.getRelativePoint(render, Point3(*at))
    inside = abs(loc.x) < PW / 2 - .1 and -PH / 2 - .05 <= loc.y < PH / 2 - EYE - .1
    return inside, loc


def look():
    global yaw, pitch, last_touch
    if not TOUCH:
        yaw += mouse.velocity[0] * 40
        pitch -= mouse.velocity[1] * 40
    else:
        dragging = mouse.left and mouse.x > 0 and not (pad and pad.btn.hovered)
        if dragging and last_touch is not None:       # первый кадр касания пропускаем, чтобы не было рывка
            yaw += (mouse.x - last_touch[0]) * 150
            pitch -= (mouse.y - last_touch[1]) * 150
        last_touch = (mouse.x, mouse.y) if dragging else None
    pitch = clamp(pitch, -85, 85)


def update():
    global pos, yaw, vy
    dt = min(time.dt, .05)
    look()

    f = held_keys['w'] - held_keys['s']
    r = held_keys['d'] - held_keys['a']
    a = radians(yaw)
    move = Vec3(sin(a) * f + cos(a) * r, 0, cos(a) * f - sin(a) * r)
    if move.length() > 0:
        move = move.normalized() * 5 * dt

    if pos.y <= 0 and held_keys['space']:
        vy = 6
    vy -= 16 * dt
    new = pos + move + Vec3(0, vy * dt, 0)
    if new.y <= 0:
        new.y, vy = 0, 0

    # переход через портал
    for src, dst in PORTALS:
        inside, loc = opening(src, new)
        entering = src.getRelativeVector(render, PVec3(*move)).z < 0
        if inside and entering and loc.z < CROSS:
            out = render.getRelativePoint(dst, Point3(-loc.x, loc.y, CROSS * 2 - loc.z))
            pos = Vec3(out.x, out.y, out.z)
            yaw += dst.rotation_y - src.rotation_y + 180
            place_camera()
            return

    # стены (кроме проёмов порталов)
    lim = ROOM - RADIUS
    free = [p for p, _ in PORTALS if opening(p, new)[0]]
    for axis in (0, 2):
        if abs(new[axis]) > lim:
            through = any(abs(p.position[axis]) > ROOM - .1 and p.position[axis] * new[axis] > 0 for p in free)
            if not through:
                new[axis] = lim if new[axis] > 0 else -lim
    pos = new
    place_camera()


def input(key):
    if key == 'escape' and not TOUCH:
        mouse.locked = not mouse.locked


place_camera()
app.run()
