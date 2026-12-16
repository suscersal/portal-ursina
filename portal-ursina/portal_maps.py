"""Карты Portal (26 шт.): прогулка по уровням. Часть игры «Сквозняк» (пункт меню «Карты Portal»).
Телефон: python ursina_mobile.py run portal_maps.py   |   ПК: python portal_maps.py [карта]
Порядок как в игре: testchmb_a_00 (первая комната) ... testchmb_a_15, escape_*, background*.
Телефон: слева ходьба, справа обзор, A — прыжок, «-»/«+» — карта, «метки» — точки сущностей, «игра» — в «Сквозняк».
ПК: WASD, мышь, пробел, Q/E — карта, F — полёт, K — метки сущностей, M — в «Сквозняк», Esc — мышь.
Без lightmap-шейдера (если картинка розовая/чёрная):  PORTAL_LM=0 python ursina_mobile.py run portal_maps.py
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
from math import sin, cos, radians
from ursina import *
from portal_loader import load_portal_map, list_maps, cast

TOUCH = bool(um and um.TOUCH)
HERE = os.path.dirname(os.path.abspath(__file__))
LIGHTMAPS = os.environ.get('PORTAL_LM', '1') != '0'
app = Ursina()
if TOUCH:
    window.fullscreen = True
window.color = color.rgb32(20, 22, 26)
for n in ('fps_counter', 'entity_counter', 'collider_counter', 'exit_button', 'cog_button'):
    w = getattr(window, n, None)
    if w:
        w.enabled = False
camera.fov = 90
camera.clip_plane_near = .05
camera.clip_plane_far = 150


def _order(name):                                # testchmb_a_00.. -> escape_* -> background*
    m = re.search(r'(\d+)', name)
    return (0 if name.startswith('testchmb') else 1 if name.startswith('escape') else 2,
            name.rstrip('0123456789_'), int(m.group(1)) if m else 0, name)


MAPS = sorted(list_maps(), key=_order)
RADIUS, EYE, STEP, SPEED, GRAV, JUMP = .35, 1.7, .5, 5.0, 20.0, 7.0
idx = MAPS.index(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1] in MAPS else 0
world = None
pos = Vec3(0, 0, 0)
yaw, pitch, vy, fly, last_touch, markers = 0.0, 0.0, 0.0, False, None, False
buttons = []
fps_s, upd_ms, hud_t = 60.0, 0.0, 0.0
DOWN, UP = Vec3(0, -1, 0), Vec3(0, 1, 0)

label = Text('', parent=camera.ui, position=(0, .47), origin=(0, 0), scale=1.1, color=color.white)
hud = Text('', parent=camera.ui, position=(-.88, .46), scale=.8, color=color.rgba32(255, 255, 255, 170))
pad = um.touch_controls() if um else None
if pad:
    pad.base.color = color.rgba32(255, 255, 255, 40)
    pad.knob.color = color.rgba32(255, 255, 255, 130)
    pad.btn.color = color.rgba32(255, 255, 255, 60)
    pad.btn.highlight_color = pad.btn.pressed_color = pad.btn.color


def back_to_game():
    os.execv(sys.executable, [sys.executable, os.path.join(HERE, 'skvoznyak.py')])


def toggle_markers():
    global markers
    markers = not markers
    if world:
        world.show_markers(markers)


def load(i):
    global idx, world, pos, vy, yaw, pitch
    idx = i % len(MAPS)
    if world:
        destroy(world)
        world = None
    world, sp = load_portal_map(MAPS[idx], lightmaps=LIGHTMAPS)
    pos, vy, yaw, pitch = Vec3(*sp), 0.0, 0.0, 0.0
    h = cast(world, pos + Vec3(0, .5, 0), DOWN, 3)
    if h:                                        # иначе (лифт без пола) — падаем на пол комнаты
        pos = Vec3(pos.x, h.point.y, pos.z)
    if markers:
        world.show_markers(True)
    label.text = f'{MAPS[idx]}  ({idx + 1}/{len(MAPS)})'


def step_map(d):
    label.text = 'загрузка...'
    invoke(load, idx + d, delay=.1)              # даём кадр, чтобы показать надпись


if TOUCH:
    for text, x, y, fn in (('-', -.38, .43, lambda: step_map(-1)), ('+', .38, .43, lambda: step_map(1)),
                           ('игра', 0, .35, back_to_game), ('метки', 0, .27, toggle_markers)):
        b = Button(text=text, x=x, y=y, scale=(.09, .07) if len(text) == 1 else (.14, .06),
                   color=color.rgba32(255, 255, 255, 60))
        b.on_click = fn
        buttons.append(b)
else:
    mouse.locked = True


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
    global pos, vy, fps_s, upd_ms, hud_t
    t0 = _time.perf_counter()
    if multi:
        poll_touch()
    if not world:
        return
    dt = min(time.dt, .05)
    look()
    f = held_keys['w'] - held_keys['s']
    r = held_keys['d'] - held_keys['a']
    a = radians(yaw)
    move = Vec3(sin(a) * f + cos(a) * r, 0, cos(a) * f - sin(a) * r)
    sp = SPEED * (3 if fly else 1)
    move = move.normalized() * sp * dt if move.length() > 0 else Vec3(0)
    world.stream(pos)                            # чанки: видимость + коллизия рядом с игроком
    world.tick(pos, dt)                          # двери

    if fly:
        up = held_keys['space'] - held_keys['left shift']
        pos += move + Vec3(0, up * sp * dt, 0)
    else:
        if move.length() > 0:                    # стены: 4 высоты × 3 направления, короткие отрезки
            d0 = move.normalized()
            for hgt in (STEP + .1, 1.0, 1.35, EYE - .1):
                o = pos + Vec3(0, hgt, 0)
                for ang in (0, 40, -40):
                    c, s_ = cos(radians(ang)), sin(radians(ang))
                    d = Vec3(d0.x * c - d0.z * s_, 0, d0.x * s_ + d0.z * c)
                    h = cast(world, o, d, RADIUS + move.length())
                    if h:
                        n = Vec3(h.normal.x, 0, h.normal.z)
                        if n.length() > .01:
                            n = n.normalized()
                            move -= n * move.dot(n)       # скольжение вдоль стены
            pos += move
        on_ground = False                        # пол
        h = cast(world, pos + Vec3(0, STEP + .3, 0), DOWN, STEP + .3 + max(.05, -vy * dt) + .05)
        if h and vy <= 0:
            pos = Vec3(pos.x, h.point.y, pos.z)
            vy, on_ground = 0.0, True
        if on_ground and held_keys['space']:
            vy = JUMP
        if not on_ground:
            vy = max(vy - GRAV * dt, -40)
            if vy > 0 and cast(world, pos + Vec3(0, EYE, 0), UP, vy * dt + .2):
                vy = 0
            pos += Vec3(0, vy * dt, 0)
        if pos.y < -500:
            load(idx)
    camera.position = pos + Vec3(0, EYE, 0)
    camera.rotation = (pitch, yaw, 0)

    upd_ms += (((_time.perf_counter() - t0) * 1000) - upd_ms) * .1      # статистика: fps / время update / чанки
    fps_s += ((1 / max(time.dt, 1e-4)) - fps_s) * .05
    hud_t += time.dt
    if hud_t > .5:
        hud_t = 0
        shown = sum(c.shown for c in world.chunks)
        hud.text = f'{fps_s:.0f} fps  upd {upd_ms:.1f} мс  чанки {shown}/{len(world.chunks)}  кол {len(world.col_nodes)}'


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
    elif key == 'm':
        back_to_game()
    elif key == 'escape' and not TOUCH:
        mouse.locked = not mouse.locked


load(idx)
if TOUCH:
    try:
        multi = Multitouch()
    except Exception as e:
        print('мультитач недоступен:', e)
app.run()
