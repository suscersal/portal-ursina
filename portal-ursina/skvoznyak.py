"""«Сквозняк»: головоломка с порталами.
Телефон: python ursina_mobile.py run skvoznyak.py   |   ПК: python skvoznyak.py
ПК: WASD, пробел, ЛКМ/ПКМ — порталы, E — взять/положить ячейку, R — заново.
"""
import ctypes as ct, json, os, random, struct, tempfile, wave
QUALITY = 1.0                         # чёткость порталов: 1.0 отлично, 0.5 быстрее
SOFTWARE = False                      # True: без virgl, рисует процессор
if SOFTWARE:
    os.environ['GALLIUM_DRIVER'] = 'llvmpipe'
try:
    import ursina_mobile as um
except ImportError:
    um = None

from panda3d.core import (loadPrcFileData, BitMask32, TextureStage, TexGenAttrib, Texture as PTexture,
                          Point3, Vec3 as PVec3, Filename, AmbientLight as PAmbient, DirectionalLight as PSun)
loadPrcFileData('', 'textures-power-2 none\nmax-texture-dimension 1024\ntexture-anisotropic-degree 8')
from math import sin, cos, radians, pi, atan2, degrees
from direct.actor.Actor import Actor
from panda3d.core import Quat, Mat4, TextureAttrib, MaterialAttrib, TransparencyAttrib
from PIL import Image, ImageDraw, ImageFilter, ImageChops
from ursina import *

TOUCH = bool(um and um.TOUCH)
if TOUCH:
    os.environ.setdefault('ALSOFT_DRIVERS', 'pulse')    # иначе OpenAL стучится в ALSA
app = Ursina()
Entity.default_shader = None
if TOUCH:
    window.fullscreen = True            # на весь экран Termux:X11
window.color = color.black
for n in ('fps_counter', 'entity_counter', 'collider_counter', 'exit_button', 'cog_button'):
    w = getattr(window, n, None)
    if w: w.enabled = False

ROOM, PIT, PW, PH, EYE, RADIUS, CROSS = 10, 3, 2.2, 3.4, 1.7, .3, .02
COLORS = (color.rgb32(30, 140, 255), color.rgb32(255, 150, 10))


# ── звуки: синтезируются при первом запуске ──
def sound(name, f0, f1, sec, noise=0.0, vol=.5, loop=False):
    path = os.path.join(tempfile.gettempdir(), f'skv_{name}.wav')
    rate, ph, out = 22050, 0.0, bytearray()
    n = int(rate * sec)
    for i in range(n):
        k = i / n
        ph += 2 * pi * (f0 + (f1 - f0) * k) / rate
        env = 1 if loop else min(1, k * 30) * (1 - k)
        v = (sin(ph) * (1 - noise) + random.uniform(-1, 1) * noise) * env * vol
        out += struct.pack('<h', int(v * 32000))
    with wave.open(path, 'wb') as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(rate); f.writeframes(bytes(out))
    s = base.loader.loadSfx(Filename.fromOsSpecific(path))
    s.setLoop(loop)
    return s


SND = {k: sound(k, *v) for k, v in {
    'shot': (900, 200, .18, .3), 'open': (250, 700, .35), 'fail': (140, 90, .2, .2),
    'warp': (200, 900, .3, .5), 'press': (500, 520, .12), 'door': (90, 160, .7, .4),
    'win': (440, 880, .9), 'die': (400, 60, .8, .2)}.items()}
HERE = os.path.dirname(os.path.abspath(__file__))
for key in ('shot', 'shot2', 'open', 'fail', 'warp', 'press', 'door', 'win', 'die'):
    for ext in ('.mp3', '.ogg', '.wav'):
        path = os.path.join(HERE, 'sounds', key + ext)
        if os.path.exists(path):
            SND[key] = base.loader.loadSfx(Filename.fromOsSpecific(path))
            break
sound('hum', 55, 55, 2, .02, .08, True).play()
WIND = sound('wind', 180, 180, 2, .95, .35, True)
WIND.setVolume(0)
WIND.play()


# ── текстуры: рисуются кодом ──
def make(base_c, grain, draw=None, stains=0):
    size = 256
    noise = Image.effect_noise((size, size), grain).point(lambda v: v - 128 + 128)
    im = Image.merge('RGB', [noise.point(lambda v, c=c: max(0, min(255, c + v - 128))) for c in base_c])
    if stains:                                      # мягкие потёки и пятна
        mask = Image.new('L', (size, size), 0)
        d = ImageDraw.Draw(mask)
        for _ in range(stains):
            x, y, r = random.randrange(size), random.randrange(size), random.randrange(8, 34)
            d.ellipse((x - r, y - r, x + r, y + r * 2), fill=random.randrange(20, 60))
        im = Image.composite(Image.new('RGB', im.size, (40, 36, 30)), im, mask.filter(ImageFilter.GaussianBlur(14)))
    if draw:
        draw(ImageDraw.Draw(im))
    t = Texture(im.convert('RGBA'))
    t.filtering = 'mipmap'
    t.src = im
    return t


def bevel(d, x0, y0, x1, y1, light, dark, w=4):
    for i in range(w):
        d.line((x0 + i, y1 - i, x0 + i, y0 + i, x1 - i, y0 + i), fill=light)
        d.line((x0 + i, y1 - i, x1 - i, y1 - i, x1 - i, y0 + i), fill=dark)


def rivets(d, pts, c):
    for x, y in pts:
        d.ellipse((x - 5, y - 5, x + 5, y + 5), fill=c)
        d.ellipse((x - 3, y - 4, x + 1, y), fill=(235, 238, 240))


CORNERS = [(22, 22), (233, 22), (22, 233), (233, 233)]


def d_panel(d):                                       # гладкая светлая плита с тонким швом
    d.rectangle((0, 0, 255, 255), outline=(150, 154, 156), width=2)
    bevel(d, 2, 2, 253, 253, (246, 247, 244), (196, 199, 198), 3)
    d.line((18, 228, 46, 228), fill=(70, 160, 170), width=4)        # метка «Сквозняка»
    d.line((18, 228, 18, 200), fill=(70, 160, 170), width=4)


def d_metal(d):                                       # матовая стальная плита
    d.rectangle((0, 0, 255, 255), outline=(52, 58, 66), width=3)
    bevel(d, 3, 3, 252, 252, (134, 143, 154), (80, 87, 97), 2)
    d.line((3, 128, 252, 128), fill=(82, 89, 99), width=2)


def d_floor(d):                                       # крупная бетонная плитка
    d.rectangle((0, 0, 255, 255), outline=(108, 111, 112), width=2)
    bevel(d, 2, 2, 253, 253, (168, 171, 170), (128, 131, 132), 2)


def d_hazard(d):
    for x in range(-256, 512, 64):
        d.polygon((x, 0, x + 32, 0, x + 288, 256, x + 256, 256), fill=(25, 25, 25))


def d_cell(d):
    for y in range(20, 256, 56):
        d.rectangle((0, y, 255, y + 18), fill=(235, 130, 30))
    for x in range(16, 256, 64):
        d.line((x, 0, x, 255), fill=(40, 44, 52), width=8)


CERAMIC = make((218, 219, 213), 4, d_panel, 1)
METAL = make((108, 116, 127), 5, d_metal, 2)
FLOOR = make((146, 149, 148), 9, d_floor, 3)
HAZARD = make((240, 190, 20), 14, d_hazard, 6)
def own(name, fallback):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'textures', name)
    for ext in ('.png', '.jpg', '.jpeg'):
        if os.path.exists(path + ext):
            try:
                im = Image.open(path + ext).convert('RGB').resize((512, 512), Image.LANCZOS)
            except OSError as e:
                print('текстура не открылась:', e)
                continue
            t = Texture(im.convert('RGBA'))
            t.filtering, t.src = 'mipmap', im
            return t
    return fallback


CERAMIC, METAL, FLOOR = own('panel', CERAMIC), own('wall', METAL), own('floor', FLOOR)
PLATE = METAL                                        # стены без порталов: металлические пластины
_plate = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'models', 'metal_block.png')
if os.path.exists(_plate):
    _im = Image.open(_plate).convert('RGB').crop((135, 8, 249, 122))
    _im = _im.point(lambda v: min(255, int(v * 1.7) + 12)).resize((512, 512), Image.LANCZOS)
    PLATE = Texture(_im.convert('RGBA'))
    PLATE.filtering, PLATE.src = 'mipmap', _im
CELL = make((66, 70, 80), 14, d_cell, 4)
GOO = make((28, 125, 92), 45, None, 30)


def box(pos, scale, tex=None, col=color.white, parent=scene, rep=None, model='cube'):
    e = Entity(parent=parent, model=model, position=pos, scale=scale, texture=tex, color=col)
    if rep:
        e.texture_scale = rep
    return e


def rgb(r, g, b):
    return color.rgb32(r, g, b)


# ── свет: запекается в текстуры при загрузке ──
LAMPS = [(x, 5.8, z) for x in (-5, 5) for z in (-6, 0, 6)]


def light_at(x, y, z, n):
    lit = .74
    for lx, ly, lz in LAMPS:
        dx, dy, dz = lx - x, ly - y, lz - z
        d2 = dx * dx + dy * dy + dz * dz
        lit += max(0, (dx * n[0] + dy * n[1] + dz * n[2]) / d2 ** .5) * 9 / (d2 + 9)
    ex, ez = ROOM - abs(x), ROOM - abs(z)          # тени в углах и у пола
    if n[1]:
        ao = min(1, .45 + .55 * min(ex, ez) / 1.6)
    else:
        ao = min(1, .5 + .5 * max(0, y) / 1.3) * min(1, .55 + .45 * (ez if n[0] else ex) / 2)
    return lit * ao


def baked(tex, w, h, reps, point, n):
    size = (int(min(1536, w * 80)), int(max(64, min(768, h * 80))))
    tw, th = max(1, round(size[0] / reps[0])), max(1, round(size[1] / reps[1]))
    tile, im = tex.src.resize((tw, th), Image.LANCZOS), Image.new('RGB', size)
    for x in range(0, size[0], tw):
        for y in range(0, size[1], th):
            im.paste(tile, (x, y))
    lw, lh = 56, 36
    lm = Image.new('RGB', (lw, lh))
    for i in range(lw):
        for j in range(lh):
            v = light_at(*point((i + .5) / lw, (j + .5) / lh), n)
            lm.putpixel((i, j), (min(255, int(v * 262)), min(255, int(v * 255)), min(255, int(v * 250 + 12))))
    t = Texture(ImageChops.multiply(im, lm.resize(size, Image.BICUBIC)).convert('RGBA'))
    t.filtering = 'mipmap'
    return t


def glow_tex(power):
    im = Image.new('RGBA', (64, 64), (255, 255, 255, 0))
    for x in range(64):
        for y in range(64):
            d = max(abs(x - 31.5), abs(y - 31.5)) / 32
            im.putpixel((x, y), (255, 255, 255, int(255 * max(0, 1 - d) ** power)))
    return Texture(im)


HALO = glow_tex(.8)


def floor_quad(x0, x1, z0, z1, y, tex, reps):
    w, h = x1 - x0, z1 - z0
    t = baked(tex, w, h, reps, lambda u, v: (x0 + u * w, y, z1 - v * h), (0, 1, 0))
    return Entity(model='quad', position=((x0 + x1) / 2, y, (z0 + z1) / 2), rotation_x=90, scale=(w, h), texture=t)


# ── комната ──
for s_ in (-1, 1):
    floor_quad(-10, 10, *sorted((s_ * PIT, s_ * 10)), 0, FLOOR, (5, 2))
    box((0, .012, s_ * (PIT + .2)), (20, .02, .4), HAZARD, rgb(215, 215, 215), rep=(20, 1))
    box((0, -2.2, s_ * (PIT + .02)), (20, 4.3, .04), METAL, rgb(75, 85, 95), rep=(8, 2))
goo = box((0, -3.6, 0), (20, .2, 20), GOO, rep=(4, 4))
box((0, -3.4, 0), (20, .02, PIT * 2), HALO, color.rgba32(60, 255, 170, 90))
box((0, 6.5, 0), (22, 1, 22), METAL, rgb(70, 74, 84), rep=(8, 8))
for x, y, z in LAMPS:
    box((x, 5.95, z), (2.6, .1, .9), col=rgb(45, 48, 56))
    box((x, 5.88, z), (2.3, .06, .65), col=rgb(255, 250, 232))
    Entity(model='quad', position=(x, 5.83, z), rotation_x=-90, scale=(5, 2.6), texture=HALO,
           color=color.rgba32(255, 236, 200, 110))

#         имя: (ось нормали, знак стены, поворот портала)
WALLS = {'s': (2, -1, 0), 'n': (2, 1, 180), 'w': (0, -1, 90), 'e': (0, 1, -90)}
wall_ent, zones_now = {}, {}


def on_wall(name, u0, u1, depth, thick, y, h, tex, col, rep=None, parent=None):
    axis, sign, _ = WALLS[name]
    p, sc = [0, y, 0], [u1 - u0, h, u1 - u0]
    p[2 - axis], p[axis], sc[axis] = (u0 + u1) / 2, sign * depth, thick
    return box(tuple(p), tuple(sc), tex, col, parent or wall_ent[name], rep)


panel_cache = {}


def wall_quad(name, u0, u1, y0, y1, inset, tex, reps):
    axis, sign, rot = WALLS[name]
    key = (name, u0, u1, y0)
    w, h, a = u1 - u0, y1 - y0, radians(rot)
    c = [0, (y0 + y1) / 2, 0]
    c[2 - axis], c[axis] = (u0 + u1) / 2, sign * (ROOM - inset)
    if key not in panel_cache:
        right, n = (-cos(a), sin(a)), (sin(a), 0, cos(a))      # «вправо» для зрителя и нормаль
        panel_cache[key] = baked(tex, w, h, reps, lambda u, v: (
            c[0] + right[0] * (u - .5) * w, y1 - v * h, c[2] + right[1] * (u - .5) * w), n)
    return Entity(parent=wall_ent[name], model='quad', position=tuple(c), rotation_y=rot + 180,
                  scale=(w, h), texture=panel_cache[key])


for name, (axis, sign, rot) in WALLS.items():
    wall_ent[name] = Entity()
    wall_quad(name, -10, 10, -4, 6, 0, PLATE, (8, 4))
    for y, col in ((.12, rgb(40, 42, 48)), (4.25, rgb(120, 205, 225)), (5.3, rgb(60, 64, 74))):
        on_wall(name, -10, 10, ROOM - .001, .002, y, .2, None, col)

# пол и потолок в свои группы: пол прячется от камеры напольного портала, потолок поднимается
wall_ent['f'], roof = Entity(), Entity()
for e in list(scene.children):
    if isinstance(e, Entity) and e.model and e.y <= .02:
        e.parent = wall_ent['f']
    elif isinstance(e, Entity) and e.model and e.y > 5:
        e.parent = roof

floor_start = Entity(parent=wall_ent['f'])
for e in list(wall_ent['f'].children):
    if e is not floor_start and e.z < -1:
        e.parent = floor_start
wall_ent['t'] = Entity()

# двери, рама и индикатор
leaves = [on_wall('n', a, a + 1.15, ROOM - .06, .08, 1.6, 3.2, METAL, rgb(255, 190, 110)) for a in (-1.15, 0)]
frame = []
for a in (-1.55, 1.2):
    frame.append(on_wall('n', a, a + .35, ROOM - .12, .24, 1.75, 3.5, HAZARD, color.white, (1, 8)))
frame.append(on_wall('n', -1.55, 1.55, ROOM - .12, .24, 3.65, .3, METAL, color.white, (3, 1)))
lamp = on_wall('n', -.35, .35, ROOM - .26, .04, 3.65, .14, None, color.red)


# ── свои .glb из папки models/ (нет файла: остаются примитивы) ──
def oval(inner=0.0, outer=.5, n=48):
    """Диск или кольцо радиусом до .5: при масштабе (ширина, высота) становится овалом."""
    v, t = [], []
    for i in range(n):
        c, sn = cos(2 * pi * i / n), sin(2 * pi * i / n)
        v += [Vec3(c * inner, sn * inner, 0), Vec3(c * outer, sn * outer, 0)]
        k, j = i * 2, (i * 2 + 2) % (n * 2)
        t += [(k, k + 1, j + 1), (k, j + 1, j)]
    return Mesh(vertices=v, triangles=t, uvs=[(p.x + .5, p.y + .5) for p in v])


MODELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'models')
_amb, _sun = PAmbient('a'), PSun('d')
_amb.setColor((.75, .76, .8, 1))
_sun.setColor((.55, .53, .5, 1))
amb, sun = render.attachNewNode(_amb), render.attachNewNode(_sun)
sun.lookAt(.4, -1, .6)


def model_files(key):
    if not os.path.isdir(MODELS):
        return []
    return [os.path.join(MODELS, n) for n in sorted(os.listdir(MODELS))
            if n.lower().endswith(('.glb', '.gltf', '.obj')) and key in n.lower()
            and not (key == 'cube' and 'reflection' in n.lower())]   # отражатель не идёт в обычные кубы


def load_glb(key, size, parent, index=0, turn=0, bottom=True):
    """Модель по слову в имени файла, подогнанная под размер size."""
    files = model_files(key)
    if not files:
        return None
    try:
        m = base.loader.loadModel(Filename.fromOsSpecific(files[index % len(files)]))
    except Exception as e:
        print('модель не загрузилась:', e)
        return None
    for ts in m.findAllTextureStages():               # без шейдеров нужна только основная текстура
        if ts.getMode() != TextureStage.M_modulate:
            m.setTextureOff(ts, 1)
    m.setMaterialOff(1)
    m.setLight(amb)
    m.setLight(sun)
    holder = Entity(parent=parent)
    m.reparentTo(holder)
    holder.m = m
    # разные загрузчики отдают разные оси, поэтому смотрим на форму модели
    lo, hi = m.getTightBounds()
    d = hi - lo
    z_up = {'button': d.z < d.y, 'door': d.y < d.z, 'gun': d.y > d.z, 'turret': d.z > d.y, 'switch': d.z > d.y}.get(key, False)
    if z_up:
        m.setHpr(turn, 90, 0)
    else:
        m.setHpr(turn + 180, 0, 0)
    lo, hi = m.getTightBounds(holder)
    k = size / max(hi - lo)
    mid = (lo + hi) / 2
    m.setScale(k)
    m.setPos(-mid.x * k, -(lo.y if bottom else mid.y) * k, -mid.z * k)
    return holder


door_model = load_glb('door', 3.6, wall_ent['n'])
if door_model:
    door_model.position = (0, 0, ROOM - .2)
    hole = Entity(parent=wall_ent['n'], model=oval(), position=(0, 1.35, ROOM - .03), scale=(2.8, 2.7),
                  color=color.black, double_sided=True)
    for e in [*leaves, *frame]:
        e.enabled = False
leaves_3d, door_open = [], 0.0
if door_model:
    for node in door_model.findAllMatches('**/*'):
        low = node.getName().lower()
        picked = any(x[0].isAncestorOf(node) for x in leaves_3d)     # не двигать створку дважды
        if 'door' in low and ('left' in low or 'right' in low) and 'track' not in low and not picked:
            lo, hi = node.getTightBounds(door_model)
            x = (lo.x + hi.x) / 2
            if abs(x) > .05:
                leaves_3d.append((node, node.getPos(door_model), 1 if x > 0 else -1))
decor_model = load_glb('turret', 1.3, scene)
if decor_model:
    decor_model.position, decor_model.rotation_y = (8.6, 0, 8.6), 225
recoil = 0.0


class Joint:
    """Кость модели; смещения и повороты задаются в мировых осях."""
    def __init__(self, actor, name, parent_name):
        self.char = actor.find('**/+Character')
        if self.char.isEmpty():
            self.char = actor
        bundle = actor.getPartBundle('modelRoot')
        joint, parent = bundle.findChild(name), bundle.findChild(parent_name)
        net = Mat4(Mat4.identMat())
        if parent:
            parent.getNetTransform(net)
        self.inv = Mat4(net)
        self.inv.invertInPlace()
        self.node = actor.controlJoint(None, 'modelRoot', name)
        self.node.setMat(joint.getDefaultValue())
        self.pos, self.quat = self.node.getPos(), self.node.getQuat()

    def local(self, v):
        return self.inv.xformVec(self.char.getRelativeVector(render, PVec3(*v)))

    def move(self, v):
        self.node.setPos(self.pos + self.local(v))

    def turn(self, angle, axis=(0, 1, 0)):
        ax, q = self.local(axis), Quat()
        ax.normalize()
        q.setFromAxisAngle(angle, ax)
        self.node.setQuat(self.quat * q)


def rig(holder, joints):
    """Словарь костей или пустой, если модель или загрузчик их не дают."""
    try:
        # в Actor заворачиваем только узел с костями и ставим на прежнее место,
        # иначе теряются масштаб и поворот родительских узлов файла
        char = holder.m.find('**/+Character')
        node = holder.m if char.isEmpty() else char
        parent = node.getParent()
        actor = Actor(node, copy=False)
        actor.reparentTo(parent)
        holder.actor = actor
        return {key: Joint(actor, name, par) for key, (name, par) in joints.items()}
    except Exception as e:
        print('анимация костей недоступна:', e)
        return {}


class Cell(Entity):
    def __init__(self, home):
        super().__init__(position=home)
        self.home = Vec3(*home)
        self.vel, self.hang = Vec3(0, 0, 0), False
        if load_glb('cube', 1, self, len(cubes), bottom=False):
            return
        tube = Cylinder(24, start=-.5)
        box((0, 0, 0), (.64, .1, .64), col=rgb(120, 240, 255), parent=self, model=tube)
        box((0, 0, 0), (.6, .8, .6), CELL, parent=self, model=tube)
        for y in (-.44, .44):
            box((0, y, 0), (.74, .12, .74), METAL, parent=self, model=tube)
        box((0, .54, 0), (.22, .08, .22), col=rgb(255, 150, 40), parent=self)


class Socket(Entity):
    def __init__(self, x, z):
        super().__init__(position=(x, 0, z))
        self.top, self.press = {}, 0.0
        model = load_glb('button', 2, self)
        if model:
            self.top = rig(model, {'top': ('portal_button_top_03', 'portal_button_root_02')})
            self.cap = box((0, .02, 0), (2.6, .01, 2.6), HALO, color.red, self)
            return
        box((0, .02, 0), (1.5, .04, 1.5), METAL, parent=self)
        for dx, dz, sx, sz in ((0, .7, 1.5, .14), (0, -.7, 1.5, .14), (.7, 0, .14, 1.26), (-.7, 0, .14, 1.26)):
            box((dx, .09, dz), (sx, .12, sz), HAZARD, parent=self)
        self.cap = box((0, .06, 0), (.8, .03, .8), col=color.red, parent=self)


#   керамические участки по стенам, стартовые места ячеек, гнёзда
BOTH, NEAR, FAR = [(-10, -4), (4, 10)], [(-10, -4)], [(4, 10)]
LEVELS = [
    ('Переправа', {'s': [(-10, 10)], 'w': BOTH, 'e': BOTH}, [], []),
    ('Груз', {'s': [(-10, 10)], 'w': NEAR, 'e': BOTH}, [(-6, .5, 7)], [(6, -7)]),
    ('Двойной вес', {'w': NEAR, 'e': FAR}, [(-5, .5, -5), (5, .5, 8)], [(7, 5), (-3, -8)]),
]
LEVELS += [
    ('Луч', {'e': BOTH}, [], []),
    ('Батут', {}, [(5, .5, 7)], [(-6, -7)]),
    ('Шторка', {'s': [(-10, 10)], 'e': BOTH}, [(-6, .5, -7)], [(6, 4.5)]),
]
EXTRA = {3: {'beam': ((-10, -7), (-10, 7))}, 4: {'pads': [(-3, -4.3), (3, 4.3)]}, 5: {'field': 6.5}}
level, cubes, plates, decor = 0, [], [], []
pads, beam, segments, field_z, lit, launch = [], None, [], None, False, 0
jumps, floor_ok, high = [], False, None
hvel, align, shake = Vec3(0, 0, 0), False, 0.0
LEVELS.append(('Полёт', {}, [], []))
EXTRA[6] = {'jump': [(4.5, -6)], 'floor': True, 'high': ('s', -4, 4, 7)}
LEVELS.append(('Баллистика', {}, [(0, 5.5, -5.5)], [(0, 4.4)]))
EXTRA[7] = {'jump': [(-4.5, -6)], 'floor': True, 'tall': True, 'tilt': (0, 2.2, -8.6), 'drop': (0, -5.5)}
tilt, drop, release = None, None, None
FIRST_GUARD = len(LEVELS)
LEVELS += [
    ('Дозор', {'s': [(-10, 10)], 'e': BOTH}, [], []),
    ('Посылка', {'e': BOTH}, [(-4, .5, -7)], []),
    ('Люк', {'s': [(-10, 10)], 'w': BOTH}, [], []),
]
EXTRA[FIRST_GUARD] = {'guards': [(0, 6.5, 180)]}
EXTRA[FIRST_GUARD + 1] = {'guards': [(7.2, 7, 90)]}
EXTRA[FIRST_GUARD + 2] = {'guards': [(0, -5, 0), (-4, 7, -90)], 'floor': True}

# уровни с кубом-отражателем и подвижной панелью
EXTRA[len(LEVELS)] = {'beam': ((-10, -7), (-10, 5)), 'screen': 0, 'mirror': True}
LEVELS.append(('Отражение', {'s': [(-10, 10)], 'e': FAR}, [(0, .5, -4)], []))
EXTRA[len(LEVELS)] = {'beam': ((-10, -7), (-10, 5)), 'screen': 0, 'mover': ('e', 5.5, 2.9, .8)}
LEVELS.append(('Поймай момент', {'e': NEAR}, [], []))

# финальный блок: механики в порядке Portal — кубы, турели, всё вместе
for _name, _zones, _cubes, _plates, _extra in (
        ('Три груза', {'w': NEAR, 'e': BOTH}, [(-6, .5, -5), (0, .5, -8), (6, .5, 6)], [(6, -7), (-6, 6), (0, 7)], {}),
        ('Под прицелом', {'w': NEAR, 'e': FAR}, [(-5, .5, -7)], [(-6, 6)], {'guards': [(6, 7, -90)]}),
        ('Караул', {'w': BOTH, 'e': BOTH}, [], [], {'guards': [(5, 6, -90), (-5, 8, 90)]}),
        ('Свет и груз', {'e': BOTH}, [(4, .5, -4)], [(4, 4.5)], {'beam': ((-10, -7), (-10, 7))}),
        ('Экзамен', {'s': [(-10, 10)], 'e': FAR}, [(0, .5, -4), (5, .5, -5)], [(-4, 8)],
         {'beam': ((-10, -7), (-10, 5)), 'screen': 0, 'mirror': True, 'guards': [(7, 8, -90)]})):
    if _extra:
        EXTRA[len(LEVELS)] = _extra
    LEVELS.append((_name, _zones, _cubes, _plates))
screen_z, mover, charge = None, None, 0.0
beam_y = EYE - .5
MOVER_HALF = 1.6


def update_movers(dt):
    """Панель ездит по стене и возит на себе порталы."""
    if not mover:
        return
    name, mid, amp, speed = mover['cfg']
    mover['t'] += dt
    u = mover['u'] = mid + amp * sin(mover['t'] * speed)
    side = 'z' if WALLS[name][0] == 0 else 'x'
    setattr(mover['panel'], side, u)
    for p in portals:
        if p.wall == name and p.stick is not None:
            p.u = u + p.stick
            setattr(p, side, p.u)


# ── Дозорный: свой враг ──
SND['alarm'] = sound('alarm', 600, 1100, .25, 0, .35)
SND['zap'] = sound('zap', 1500, 300, .07, .5, .35)
VOICE = {}                                           # голос турели: sounds/Turret_turret_<вид>_*.wav
for _kind in ('active', 'search', 'autosearch'):
    _dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sounds')
    VOICE[_kind] = [base.loader.loadSfx(Filename.fromOsSpecific(os.path.join(_dir, f)))
                    for f in sorted(os.listdir(_dir) if os.path.isdir(_dir) else [])
                    if f.startswith(f'Turret_turret_{_kind}_')]
SEE, AIM = 14, .8                                    # дальность зрения и время на прицеливание
guards, health = [], 100.0


GUARD_FILE = os.path.join(MODELS, 'guard.glb')


def base_only(root):
    """Убрать из самой геометрии всё, кроме основной текстуры: камеры порталов иначе рисуют модель белой."""
    for path in root.findAllMatches('**/+GeomNode'):
        node = path.node()
        for k in range(node.getNumGeoms()):
            state = node.getGeomState(k)
            tex = state.getAttrib(TextureAttrib)
            if not tex:
                continue
            clean = TextureAttrib.make()
            for j in range(tex.getNumOnStages()):
                stage = tex.getOnStage(j)
                if stage.getMode() == TextureStage.M_modulate:
                    clean = clean.addOnStage(stage, tex.getOnTexture(stage))
            state = state.removeAttrib(MaterialAttrib).removeAttrib(TransparencyAttrib)
            node.setGeomState(k, state.setAttrib(clean))
    root.setShaderOff(1)


def load_guard_actor():
    """Модель игрока из models/guard.glb с её собственными клипами."""
    if not os.path.exists(GUARD_FILE):
        return None
    try:
        import gltf                                   # встроенный загрузчик Panda клипы не читает
        model = NodePath(gltf.load_model(Filename.fromOsSpecific(GUARD_FILE)))
        for ts in model.findAllTextureStages():
            if ts.getMode() != TextureStage.M_modulate:
                model.setTextureOff(ts, 1)
        model.setMaterialOff(1)
        actor = Actor(model)
        base_only(actor)
        print('клипы модели:', actor.getAnimNames())
        lo, hi = actor.getTightBounds()
        actor.setScale(1.4 / (hi.y - lo.y))
        actor.setLight(amb)
        actor.setLight(sun)
        return actor
    except Exception as e:
        print('модель с анимациями не загрузилась:', e)
        return None


class Guard(Entity):
    def __init__(self, x, z, facing):
        super().__init__(position=(x, 0, z), rotation_y=facing)
        self.facing, self.alert, self.tip, self.dead, self.vy, self.cool = facing, 0.0, 0.0, False, 0.0, 0.0
        self.was_seen, self.idle = False, random.uniform(2, 8)
        self.thrash, self.rig = 0.0, {}
        self.raw = Vec3(x, .7, z)
        self.fragile = False
        self.body = Entity(parent=self)
        dark, steel = rgb(38, 48, 66), rgb(120, 135, 155)
        for sx in (-.3, .3):
            box((sx, .1, 0), (.2, .2, .8), HAZARD, parent=self.body)
        box((0, .45, 0), (.32, .55, .32), col=steel, parent=self.body)
        self.head = Entity(parent=self.body, y=.98)
        box((0, 0, 0), (.62, .46, .5), col=dark, parent=self.head)
        self.visor = box((0, .06, .26), (.48, .09, .03), col=color.cyan, parent=self.head)
        self.pods = []
        for side in (-1, 1):
            pod = Entity(parent=self.head, x=side * .3)
            box((0, -.04, 0), (.14, .22, .34), HAZARD, parent=pod)
            barrel = box((0, -.04, .28), (.06, .06, .28), col=steel, parent=pod)
            flash = box((0, -.04, .47), (.14, .14, .08), col=color.yellow, parent=pod)
            flash.enabled = False
            self.pods.append((side, pod, barrel, flash))
        self.dish = box((0, .36, 0), (.34, .05, .08), col=color.cyan, parent=self.head)
        self.via = None
        self.beam2 = box((0, -9, 0), (.02, .02, 1), col=color.rgba32(255, 60, 60, 160))
        decor.append(self.beam2)
        self.sight = box((0, .06, .3), (.015, .015, 1), col=color.rgba32(255, 60, 60, 160), parent=self.head)

        self.actor, self.clip, self.since = load_guard_actor(), None, 0.0
        if self.actor:                                # свой корпус прячется, остаётся только прицельный луч
            stack = [self.body]
            while stack:
                e = stack.pop()
                stack += list(e.children)
                if e is not self.sight:
                    e.visible_self = False
            self.actor.reparentTo(self)
            self.actor.setH(180)                      # модель смотрит в обратную сторону
            self.rig_up()
            self.sight.world_parent = scene           # луч идёт от глаза модели в мировых координатах
            decor.append(self.sight)

    def rig_up(self):
        """Свои руки на кости турели: створки, стволы, прицел, антенна."""
        names = {'aim': 'Aim_LR_7', 'wl': 'LFT_Wing_2', 'wr': 'RT_Wing_5', 'gl': 'LFT_Gun1_0', 'gl2': 'LFT_Gun2_1',
                 'gr': 'RT_Gun1_3', 'gr2': 'RT_Gun2_4', 'ant': 'antenna_bone_11'}
        have = {j.getName() for j in self.actor.getJoints()}
        self.rig = {k: self.actor.controlJoint(None, 'modelRoot', n) for k, n in names.items() if n in have}
        self.rest = {k: j.getPos() for k, j in self.rig.items()}
        self.open = 0.0

    def animate(self, dt, want, yaw, shot, wild=False):
        """Как в Portal: заметила — створки выезжают со стволами; потеряла — прячутся."""
        if not self.actor or not self.rig:
            return
        self.open = lerp(self.open, 1.0 if want else 0.0, min(1, dt * (14 if want else 5)))
        t = time.time() * 23 + self.x
        for k, j in self.rig.items():
            r = self.rest[k]
            if k in ('wl', 'wr'):
                side = -1 if k == 'wl' else 1
                flap = sin(t + side) * .06 if wild else 0
                j.setX(r.x + side * (.13 * self.open + flap))
            elif k[0] == 'g':                               # стволы по очереди отдают назад
                kick = .045 if shot and (int(time.time() * 16) + (k[1] == 'r')) % 2 else 0
                j.setZ(r.z + kick)
            elif k == 'ant':
                j.setY(r.y + .09 * self.open)
        if 'aim' in self.rig:
            self.rig['aim'].setH(sin(t * .7) * 35 if wild else -yaw)

    def knock(self):
        if not self.dead:
            self.dead = True
            self.sight.enabled = self.beam2.enabled = False
            self.thrash = 1.3                        # упав, палит во все стороны
            SND['die'].play()

    def say(self, kind):
        if VOICE[kind] and (self.position - pos).length() < 16:
            random.choice(VOICE[kind]).play()

    def through_portal(self):
        """Виден ли игрок в портале: его «отражение» за входом и линия через овал."""
        if not linked():
            return None
        eye = Vec3(self.x, self.y + (.75 if self.actor else 1), self.z)
        for src, dst in (portals, portals[::-1]):
            loc = dst.getRelativePoint(render, Point3(*(pos + Vec3(0, 1, 0))))
            front = src.getRelativePoint(render, Point3(*eye))
            if loc.z <= 0 or front.z <= 0:
                continue
            v = render.getRelativePoint(src, Point3(-loc.x, loc.y, -loc.z))
            image = Vec3(v.x, v.y, v.z)
            back = src.getRelativePoint(render, Point3(*image))
            k = front.z / (front.z - back.z)
            x, y = front.x + (back.x - front.x) * k, front.y + (back.y - front.y) * k
            if (x / (PW / 2)) ** 2 + (y / (PH / 2)) ** 2 < 1:
                hit = eye + (image - eye) * k
                h = src.getRelativePoint(render, Point3(*hit))      # та же точка на выходном портале
                o = render.getRelativePoint(dst, Point3(-h.x, h.y, .03))
                return image - Vec3(0, 1, 0), hit, Vec3(o.x, o.y, o.z)
        return None

    def aim_at(self, target):
        d = target - self.position
        dist = (d.x * d.x + d.z * d.z) ** .5
        angle = (degrees(atan2(d.x, d.z)) - self.facing + 180) % 360 - 180
        return abs(angle) < 50 and dist < SEE and -1 < d.y < 3, angle, dist

    def sees(self):
        direct = self.aim_at(pos)
        self.via = None
        if not direct[0]:
            found = self.through_portal()
            if found and self.aim_at(found[0])[0]:
                self.via = found[1], found[2]
                return self.aim_at(found[0])
        return direct

    def tick(self, dt):
        global health
        if self.y > 0 or self.vy:                    # падает после портала
            self.vy -= 16 * dt
            self.y = max(0, self.y + self.vy * dt)
            if not self.y:
                self.vy = 0
                if self.fragile:                     # отпустили не у самого пола: заваливается
                    self.fragile = False
                    self.knock()
        if self.dead:                                # заваливается набок и гаснет
            self.thrash = max(0, self.thrash - dt)
            wild = self.thrash > 0
            if wild and int(time.time() * 9) % 2:
                SND['zap'].play()
            self.animate(dt, wild, 0, wild, wild)
            self.tip = min(1, self.tip + dt * 2.5)
            self.body.rotation_z = 90 * self.tip ** 2
            self.body.y = .35 * self.tip
            self.visor.color = color.cyan if self.tip < 1 and int(time.time() * 14) % 2 else color.black
            for side, pod, barrel, flash in self.pods:
                flash.enabled = False
            return
        seen, angle, dist = self.sees()
        if seen and not self.was_seen:
            self.say('active') if VOICE['active'] else SND['alarm'].play()
        elif self.was_seen and not seen:
            self.say('search')
            self.idle = 5.0
        self.was_seen = seen
        self.idle -= dt
        if not seen and self.idle <= 0:
            self.idle = random.uniform(5, 10)
            self.say('autosearch')
        self.alert = clamp(self.alert + (dt if seen else -dt * .7), 0, AIM)
        firing = seen and self.alert >= AIM
        sweep = clamp(angle, -50, 50) if seen else sin(time.time() * 1.3 + self.x) * 40
        self.head.rotation_y = lerp(self.head.rotation_y, sweep, min(1, dt * 6))
        self.dish.rotation_y += dt * (600 if seen else 120)
        self.visor.color = color.red if firing else color.orange if seen else color.cyan
        self.sight.scale_z = min(dist, SEE) if seen else 5
        eye = Vec3(self.x, self.y + (.75 if self.actor else 1), self.z)
        if self.via:                                 # луч до портала и дальше из второго
            hit, exit_at = self.via
            self.sight.scale_z = (hit - eye).length() - .3
            end = pos + Vec3(0, 1, 0)                 # та же точка, чьё отражение целили: луч без излома
            self.beam2.enabled = True
            self.beam2.position = (exit_at + end) / 2
            self.beam2.scale_z = (end - exit_at).length()
            self.beam2.look_at(end)
        else:
            self.beam2.enabled = False
        self.sight.z = .3 + self.sight.scale_z / 2
        if self.actor:
            a = radians(self.facing)
            start = eye + Vec3(sin(a), 0, cos(a)) * .23
            turn = radians(self.facing + sweep)
            end = self.via[0] if self.via else pos + Vec3(0, 1.2, 0) if seen else start + Vec3(sin(turn), 0, cos(turn)) * 5
            self.sight.position = (start + end) / 2
            self.sight.scale = Vec3(.015, .015, (end - start).length())
            self.sight.look_at(end)
        self.cool -= dt
        shot = firing and self.cool <= 0
        if shot:
            self.cool = .12
            SND['zap'].play()
            source = self.via[1] if self.via else self.position
            to = (source - pos).normalized()
            path = [(eye, self.via[0]), (self.via[1], pos + Vec3(0, 1, 0))] if self.via else [(eye, pos + Vec3(0, 1, 0))]
            for other in guards:                     # другой дозорный на линии огня получает своё
                for a, b in path:
                    ab, p = b - a, Vec3(other.x, 1, other.z) - a
                    k = clamp(p.dot(ab) / max(.01, ab.dot(ab)), 0, 1)
                    if other is not self and (p - ab * k).length() < .5:
                        other.knock()
            shield = carry and (carry.position - pos).dot(Vec3(to.x, 0, to.z)) > .7
            if not shield:
                health -= 7
        self.animate(dt, seen, sweep, shot)
        for side, pod, barrel, flash in self.pods:   # боковые блоки выезжают, стволы отдают назад
            pod.x = lerp(pod.x, side * (.46 if seen else .3), min(1, dt * 8))
            barrel.z = .2 if shot else lerp(barrel.z, .28, min(1, dt * 14))
            flash.enabled = firing and self.cool > .07


def in_oval(p, at):
    loc = p.getRelativePoint(render, Point3(*at))
    return (loc.x / (PW / 2)) ** 2 + (loc.y / (PH / 2)) ** 2 < 1


def update_guards(dt):
    global health
    health = min(100, health + 12 * dt)
    for g in guards:
        if not g.dead:
            for c in cubes:
                if c is not carry and not c.hang and c.vel.length() > 3 and \
                        (Vec2(c.x - g.x, c.z - g.z)).length() < 1.1 and c.y < 2.5:
                    g.knock()
            if linked() and g is not grabbed:
                for src, dst in (portals, portals[::-1]):
                    if src.wall == 'f' and in_oval(src, g.position):
                        g.position = dst.position + dst.forward * .9
                        g.vy = -.1
                        g.knock()
                        break
        if g is grabbed and not g.dead:              # в руках: перед игроком, дрыгается и не стреляет
            a = radians(yaw)
            h = camera.world_position + camera.forward * 1.5     # едет за взглядом, в том числе вверх и вниз
            g.raw = Vec3(h.x, max(pos.y + .7, h.y - .4), h.z)   # середина корпуса, без упора в стену
            if at_portal(g.raw):                                # у портала стена не держит
                g.position = g.raw - Vec3(0, .7, 0)
            else:
                g.position = Vec3(clamp(h.x, -9.5, 9.5), g.raw.y - .7, clamp(h.z, -9.5, 9.5))
            g.rotation_y = g.facing = yaw
            g.vy, g.alert = 0, 0
            g.sight.enabled = g.beam2.enabled = False
            g.animate(dt, True, 0, False, True)
        else:
            g.tick(dt)
    hurt.alpha = clamp((100 - health) / 110, 0, .85)
    if health <= 0:
        SND['die'].play()
        restart(level)


def load_extra(cfg):
    global health
    health = 100.0
    guards.clear()
    for spec in cfg.get('guards', []):
        g = Guard(*spec)
        guards.append(g)
        decor.append(g)
    if decor_model:
        decor_model.enabled = not guards
    global beam, field_z, lit, launch, floor_ok, high, hvel, align, shake
    hvel, align, shake = Vec3(0, 0, 0), False, 0.0
    floor_ok, high = cfg.get('floor', False), cfg.get('high')
    roof.y = 5 if high or cfg.get('tall') else 0
    global tilt, drop, release
    tilt, drop, release = cfg.get('tilt'), cfg.get('drop'), None
    if tilt:                                          # панель под 45°: из неё вылетают по дуге
        holder = Entity(position=tilt, rotation_x=-45)
        Entity(parent=holder, model='quad', scale=(3.2, 4.4), z=-.01, texture=CERAMIC, double_sided=True)
        holder.parent = wall_ent['t']
        decor.append(holder)
        decor.append(box((0, .8, tilt[2] - .9), (2.4, 1.6, .5), METAL, parent=wall_ent['t']))
    if drop:                                          # подвешенный груз и кнопка сброса
        release = build_switch(4.5, -5)
        decor.append(release)
        decor.append(box((drop[0], 8.6, drop[1]), (1.4, 4.6, 1.4), METAL, color.rgba32(150, 160, 175, 120)))
        for c in cubes:
            c.hang = True
    jumps.clear()
    if high:                                          # высокий зал и панель под потолком
        for name in WALLS:
            decor.append(wall_quad(name, -10, 10, 6, 11, 0, PLATE, (8, 2)))
        name, u0, u1, y = high
        decor.append(wall_quad(name, u0, u1, y - 1.8, y + 1.8, .004, CERAMIC, ((u1 - u0) / 2, 2)))
    if floor_ok:
        decor.append(box((0, .006, -6.3), (18, .01, 5.4), CERAMIC, parent=wall_ent['f'], rep=(9, 3)))
    for x, z in cfg.get('jump', []):
        jumps.append((x, z))
        decor.append(box((x, .06, z), (1.6, .12, 1.6), HAZARD))
        decor.append(box((x, .14, z), (1.1, .06, 1.1), col=rgb(255, 120, 60)))
    global grabbed
    grabbed = None
    global screen_z, mover, charge
    screen_z, mover, charge = cfg.get('screen'), None, 0.0
    global beam_y
    beam_y = .5 if cfg.get('mirror') else EYE - .5      # на уровне с отражателем луч идёт через центр куба
    if screen_z is not None:                          # экран режет только луч, игрок проходит
        decor.append(Entity(model='quad', position=(0, beam_y, screen_z), scale=(20, .9),
                            color=color.rgba32(255, 180, 40, 90), double_sided=True))
    if 'mover' in cfg:
        name, mid = cfg['mover'][:2]
        panel = on_wall(name, -MOVER_HALF, MOVER_HALF, ROOM, .006, PH / 2, PH + .3, CERAMIC, color.white, (2, 2))
        mover = {'cfg': cfg['mover'], 'panel': panel, 'u': mid, 't': 0.0}
        decor.append(panel)
    if cfg.get('mirror'):                             # линза на высоте луча и «нос» по направлению
        for c in cubes:
            c.mirror = True
            old = list(c.children)
            model = load_glb('reflection', 1, c, bottom=False)     # линза смотрит по лучу
            if model:
                for glass in model.m.findAllMatches('**/*Glass*'):
                    glass.removeNode()                             # без материала стекло стало бы белым
                for e in old:
                    destroy(e)
            else:
                box((0, 0, .5), (.2, .2, .2), col=color.white, parent=c)
    pads.clear(); segments.clear()
    beam, field_z, lit, launch = cfg.get('beam'), cfg.get('field'), False, 0
    for x, z in cfg.get('pads', []):
        pads.append((x, z))
        decor.append(box((x, .06, z), (1.6, .12, 1.6), HAZARD))
        decor.append(box((x, .14, z), (1.1, .06, 1.1), col=rgb(80, 200, 255)))
    if beam:
        (ex, ez), (rx, rz) = beam
        decor.append(box((ex + .15, beam_y, ez), (.3, .6, .6), METAL))
        target = box((rx + .15, beam_y, rz), (.3, 1, 1), col=color.red)
        decor.append(target)
        holder = Entity(position=(rx + .25, beam_y, rz), rotation_y=90)
        if load_glb('catcher', 1.4, holder, bottom=False):
            target.scale, target.x = (.12, .25, .25), rx + .6
        decor.append(holder)
        for _ in range(6):
            seg = box((0, -9, 0), (.06, .06, .06), col=rgb(255, 70, 70))
            seg.enabled = False
            segments.append(seg)
            decor.append(seg)
        segments.append(target)
    if field_z is not None:
        e = Entity(model='quad', position=(0, 2, field_z), scale=(20, 4), color=color.rgba32(90, 190, 255, 60),
                   double_sided=True)
        decor.append(e)


def trace_beam():
    """Луч идёт до стены; попав в портал, продолжается из второго."""
    global lit
    (ex, ez), (rx, rz) = beam
    *lines, target = segments
    at, d, hit_target = Vec3(ex + .3, beam_y, ez), Vec3(1, 0, 0), False
    for seg in lines:
        seg.enabled = False
    used = []
    for seg in lines:
        t, name = min(((sign * ROOM - at[axis]) / d[axis], n) for n, (axis, sign, _) in WALLS.items()
                      if d[axis] * sign > .001)
        cube, blocked = None, False
        if screen_z is not None and abs(d.z) > .001 and 0 < (screen_z - at.z) / d.z < t:
            t, blocked = (screen_z - at.z) / d.z, True
        for c in cubes:                               # ближайший отражатель на пути
            if not getattr(c, 'mirror', False) or c in used or abs(c.y - at.y) > .9:
                continue
            k = (c.x - at.x) * d.x + (c.z - at.z) * d.z
            if 0 < k < t and (c.x - at.x - d.x * k) ** 2 + (c.z - at.z - d.z * k) ** 2 < .3:
                t, cube = k, c
        end = Vec3(cube.x, at.y, cube.z) if cube else at + d * t
        seg.enabled = True
        seg.position = (at + end) / 2
        seg.rotation_y = degrees(atan2(end.x - at.x, end.z - at.z))
        seg.scale = (.06, .06, max(.06, (end - at).length()))
        if cube:
            used.append(cube)
            yaw = round(cube.rotation_y / 15) * 15     # шаг 15°, чтобы целиться было легко
            if cube is not carry:
                cube.rotation_y = yaw                  # «нос» смотрит ровно туда же, куда луч
            a = radians(yaw)
            at, d = end, Vec3(sin(a), 0, cos(a))
            continue
        if blocked:
            break
        if abs(end.x - rx) < .1 and abs(end.z - rz) < 1:
            hit_target = True
            break
        src = next((p for p in portals if p.wall == name and abs(end[2 - WALLS[name][0]] - p.u) < PW / 2), None)
        if not (src and linked()):
            break
        dst = portals[1 - portals.index(src)]
        loc = src.getRelativePoint(render, Point3(*end))
        dl = src.getRelativeVector(render, PVec3(*d))
        o = render.getRelativePoint(dst, Point3(-loc.x, loc.y, .02))
        v = render.getRelativeVector(dst, PVec3(-dl.x, dl.y, -dl.z))
        at, d = Vec3(o.x, o.y, o.z), Vec3(v.x, v.y, v.z)
    global charge
    if hit_target and mover:
        charge = 3.0                                  # приёмник держит заряд 3 с
    lit = hit_target or charge > 0
    target.color = color.green if lit else color.red


# ── прогресс и лучшее время ──
SAVE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'save.json')
try:
    with open(SAVE) as fh:
        progress = json.load(fh)
except (OSError, ValueError):
    progress = {'level': 0, 'best': {}}


def save():
    try:
        with open(SAVE, 'w') as fh:
            json.dump(progress, fh)
    except OSError as e:
        print('не удалось сохранить:', e)
SWITCHES = {0: (6, -6)}                              # уровень: где стоит переключатель
OPEN_TIME = 20
switch_pos, timer = None, 0.0


def build_switch(x, z):
    root = Entity(position=(x, 0, z))
    if not load_glb('switch', 1.3, root):
        box((0, .55, 0), (.22, 1.1, .22), METAL, parent=root)
        box((0, 1.16, 0), (.34, .14, .34), col=color.red, parent=root)
    root.lamp = box((0, .02, 0), (1.6, .01, 1.6), HALO, color.red, root)
    return root


def load_level(n):
    global level, switch_pos, timer
    level = n % len(LEVELS)
    for e in [*decor, *cubes, *plates]:
        destroy(e)
    decor.clear(); cubes.clear(); plates.clear()
    _, zones, cube_at, plate_at = LEVELS[level]
    for name, (axis, sign, rot) in WALLS.items():
        zones_now[name] = zones.get(name, [])
        for a, b in zones_now[name]:
            decor.append(wall_quad(name, a, b, 0, 4, .004, CERAMIC, ((b - a) / 2, 2)))
    for p in cube_at:
        cubes.append(Cell(p))
    plates.extend(Socket(*p) for p in plate_at)
    load_extra(EXTRA.get(level, {}))
    switch_pos, timer = None, 0.0
    if level in SWITCHES:
        x, z = SWITCHES[level]
        switch_pos = build_switch(x, z)
        decor.append(switch_pos)


# ── порталы ──
def ring_glow():
    im = Image.new('RGBA', (128, 128), (255, 255, 255, 0))
    for x in range(128):
        for y in range(128):
            r = ((x - 63.5) ** 2 + (y - 63.5) ** 2) ** .5 / 64
            im.putpixel((x, y), (255, 255, 255, int(235 * max(0, 1 - abs(r - .76) / .24) ** 1.6)))
    return Texture(im)


GLOW_RING = ring_glow()


DISCS = []
sheet = os.path.join(HERE, 'textures', 'portals.png')
if os.path.exists(sheet):
    im = Image.open(sheet).convert('RGB')
    for x in (256, 514):                             # левый и правый цветной диск на листе
        disc = im.crop((x, 0, x + 128, 128))
        DISCS.append(Texture(disc.convert('RGBA')))
    COLORS = tuple(rgb(*im.getpixel((x + 64, 64))) for x in (256, 514))


RINGS = []                                           # анимация: 8×4 кадра на цвет
for _name in ('blue', 'orange'):
    _file = os.path.join(HERE, 'textures', f'portal_{_name}.png')
    if os.path.exists(_file):
        RINGS.append(Texture(Image.open(_file).convert('RGBA')))


def animate_portals():
    for i, p in enumerate(portals):
        if p.ring:
            f = int(time.time() * 20 + i * 13) % 32
            p.ring.texture_offset = Vec2(f % 8 / 8, 1 - (f // 8 + 1) / 4)


class Portal(Entity):
    def __init__(self, i):
        super().__init__()
        self.wall, self.u, self.stick = None, 0, None
        self.vis = Entity(parent=self)               # только это растёт при открытии, сам портал без масштаба
        self.surface = Entity(parent=self.vis, model=oval(), scale=(PW, PH), z=.012, double_sided=True)
        self.surface.setShaderOff(1)
        self.surface.hide(BitMask32(0b110))
        self.rim = Entity(parent=self.vis, model=oval(.485, .53), scale=(PW, PH), z=.022,
                          color=COLORS[i], double_sided=True)
        self.ring = None
        if len(RINGS) == 2:                          # живое кольцо вместо свечения и плоского ободка
            self.rim.enabled = False
            self.ring = Entity(parent=self.vis, model='quad', scale=(PW * 1.35, PH * 1.35), z=.025,
                               texture=RINGS[i], color=color.white, double_sided=True)
            self.ring.texture_scale = Vec2(1 / 8, 1 / 4)
        else:
            Entity(parent=self.vis, model='quad', scale=(PW * 1.38, PH * 1.3), z=.006, texture=GLOW_RING,
                   color=COLORS[i], double_sided=True)
        self.enabled = False


portals = [Portal(0), Portal(1)]
base.cam.node().setCameraMask(BitMask32.bit(0))
camera.fov, camera.clip_plane_near = 90, .02
cams, texs, flips = [], [], []
for i in range(2):
    buf = base.win.makeTextureBuffer(f'p{i}', int(base.win.getXSize() * QUALITY), int(base.win.getYSize() * QUALITY))
    buf.setSort(-100)
    buf.setClearColor((0, 0, 0, 1))
    t = buf.getTexture()
    t.setWrapU(PTexture.WMClamp); t.setWrapV(PTexture.WMClamp)
    flip = Entity().attachNewNode(f'flip{i}')
    flip.setH(180)
    c = base.makeCamera(buf, lens=base.cam.node().getLens())
    c.reparentTo(flip)
    c.node().setCameraMask(BitMask32.bit(i + 1))
    cams.append(c); texs.append(t); flips.append(flip)


def linked():
    return all(p.wall for p in portals)


def refresh():
    ts = TextureStage.getDefault()
    for i, p in enumerate(portals):
        out, s, bit = portals[1 - i], p.surface, BitMask32.bit(i + 1)
        for e in [*wall_ent.values(), *portals, floor_start]:
            e.show(bit)
        if linked():                                # камера за стеной выхода: стену и выход не рисуем
            flips[i].reparentTo(out)
            flips[i].setPos(0, 0, 0)
            wall_ent[out.wall].hide(bit)
            if out.wall == 't':                     # всё, что позади наклонной панели
                wall_ent['s'].hide(bit)
                floor_start.hide(bit)
            out.hide(bit)
            s.color = color.white
            s.setTexture(texs[i], 1)
            s.setTexGen(ts, TexGenAttrib.MWorldPosition)
            s.setTexProjector(ts, render, base.cam)
        else:
            s.clearTexture(); s.clearTexGen(); s.clearProjectTexture(ts)
            if DISCS:
                s.setTexture(DISCS[i]._texture, 1)
                s.color = color.white
            else:
                s.color = COLORS[i].tint(-.3)


def shoot(i):
    if editing:
        return edit(i == 0)
    start, d = camera.world_position, camera.forward
    t, name = min(((sign * ROOM - start[axis]) / d[axis], n) for n, (axis, sign, _) in WALLS.items()
                  if d[axis] * sign > .001)
    SND.get('shot2' if i else 'shot', SND['shot']).play()
    other = portals[1 - i]
    if tilt:
        c, n = Vec3(*tilt), Vec3(0, .7071, .7071)
        if d.dot(n) < -.001:
            k = (c - start).dot(n) / d.dot(n)
            off = start + d * k - c
            if 0 < k < t and abs(off.x) < 1.6 and (off.y ** 2 + off.z ** 2) ** .5 < 2.2:
                return place(i, 't', 0, c + n * .02, (-45, 0, 0))
    if d.y < -.001 and -start.y / d.y < t:            # прицел упирается в пол
        hit = start - d * (start.y / d.y)
        if not (floor_ok and abs(hit.x) < 9 and -9 < hit.z < -3.6):
            return SND['fail'].play()
        x, z = clamp(hit.x, -7.8, 7.8), clamp(hit.z, -7.3, -5.3)
        if drop and abs(x - drop[0]) < 2.5:
            x, z = drop
        near_pad = any(abs(x - px) < 2 and abs(z - pz) < 2 for px, pz in jumps)
        if near_pad or (other.wall == 'f' and abs(other.x - x) < PW + .3):
            return SND['fail'].play()
        turn = 180 if cos(radians(yaw)) >= 0 else 0      # верх портала смотрит от игрока, вид не вверх ногами
        return place(i, 'f', x, Vec3(x, .012, z), (-90, turn, 0))
    axis, sign, rot = WALLS[name]
    hit = start + d * t
    u, y = hit[2 - axis], PH / 2
    zone = next(((a, b) for a, b in zones_now[name] if a <= u <= b), None)
    if high and name == high[0] and high[1] <= u <= high[2] and abs(hit.y - high[3]) < 1.8:
        zone, y = (high[1], high[2]), high[3]
    elif not -.5 < hit.y < 4.5:
        zone = None
    on_mover = mover and name == mover['cfg'][0] and abs(u - mover['u']) <= MOVER_HALF
    if on_mover:
        zone, y = (mover['u'] - MOVER_HALF, mover['u'] + MOVER_HALF), PH / 2
    if zone is None:
        return SND['fail'].play()
    u = clamp(u, zone[0] + PW / 2 + .15, zone[1] - PW / 2 - .15)
    if other.wall == name and abs(other.u - u) < PW + .3 and abs(other.y - y) < PH:
        return SND['fail'].play()
    pos3 = [0, y, 0]
    pos3[axis], pos3[2 - axis] = sign * (ROOM - .01), u
    place(i, name, u, Vec3(*pos3), (0, rot, 0))
    if on_mover:
        portals[i].stick = u - mover['u']


def place(i, wall, u, at, rotation):
    global recoil
    p = portals[i]
    p.wall, p.u, p.enabled, p.stick = wall, u, True, None
    p.position, p.rotation = at, Vec3(*rotation)
    p.vis.scale, recoil = .1, 1
    for g in glow:
        g.color = COLORS[i]
    SND['open'].play()
    refresh()
    sparks(p, COLORS[i])


# ── игрок и интерфейс ──
gun = Entity(parent=camera, position=(.3, -.24, .52), rotation=(-3, -6, 0), scale=.75)
box((0, 0, -.02), (.09, .12, .18), HAZARD, parent=gun)
box((0, -.11, -.07), (.05, .11, .06), col=rgb(45, 48, 55), parent=gun)
glow = [box((0, .015, .09), (.05, .05, .04), col=COLORS[0], parent=gun)]
for x in (-.04, .04):
    box((x, .015, .14), (.016, .03, .14), METAL, parent=gun)
    glow.append(box((x, .015, .22), (.022, .036, .025), col=COLORS[0], parent=gun))
tool = load_glb('gun', .55, gun, bottom=False)
if tool:
    for e in [c for c in gun.children if c is not tool]:
        e.enabled = False
    glow = [box((0, .075, .06), (.02, .02, .05), col=COLORS[0], parent=gun)]
    gun.position, gun.scale = (.12, -.085, .28), .34    # маленький и близко: не лезет в стены
else:
    gun.setDepthTest(False); gun.setBin('fixed', 10)
gun.hide(BitMask32(0b110))
GUN_HOME = Vec3(*gun.position)
Entity(parent=camera.ui, model='circle', scale=.008)
msg = Text(text='', origin=(0, 0), y=.42, scale=1.1)

START = Vec3(0, 0, -7)
pos, yaw, pitch, vy = Vec3(*START), 0.0, 0.0, 0.0
carry, pressed, won = None, False, False
grabbed = None
last_touch, buttons = None, []
pad = um.touch_controls() if um else None


last_exit = None


def through(point, reach, depth):
    """Если точка ушла в портал (ближе reach к плоскости), вернуть её место у второго портала."""
    if not linked():
        return None
    for src, dst in (portals, portals[::-1]):
        loc = src.getRelativePoint(render, Point3(*point))
        if abs(loc.x) < PW / 2 and abs(loc.y) < PH / 2 and -2 < loc.z < reach:
            if dst.wall == 'f':
                return Vec3(dst.x, .5, dst.z)
            global last_exit
            last_exit = dst
            out = render.getRelativePoint(dst, Point3(-loc.x, loc.y, max(depth, -loc.z)))
            return Vec3(out.x, out.y, out.z)
    return None


ghost, ghost_of = None, None


def at_portal(point):
    """Связанный портал, в проём которого сейчас просунута точка (или почти просунута)."""
    if linked():
        for src, dst in (portals, portals[::-1]):
            loc = src.getRelativePoint(render, Point3(*point))
            if abs(loc.x) < PW / 2 and abs(loc.y) < PH / 2 and -2 < loc.z < .9:
                return src, dst
    return None


def update_ghost():
    """Предмет в руках у портала, как у дырки: второй его экземпляр выглядывает из другого портала."""
    global ghost, ghost_of
    item = carry or grabbed
    pair = item and at_portal(item.position + Vec3(0, .7 if item is grabbed else 0, 0))
    if ghost and (not pair or item is not ghost_of):
        ghost.removeNode()
        ghost, ghost_of = None, None
    if not pair:
        return
    if not ghost:
        ghost, ghost_of = render.attachNewNode('ghost'), item
        item.instanceTo(ghost)                       # тот же самый объект, вместе с анимацией
    src, dst = pair
    back = Mat4(src.getMat(render))
    back.invertInPlace()
    ghost.setMat(back * Mat4.rotateMat(180, Vec3(0, 1, 0)) * dst.getMat(render))


def fly_cells(dt):
    """Свободный груз: тяжесть, отскок от стен, порталы с сохранением скорости."""
    for c in cubes:
        if c is carry or c.hang:
            continue
        c.vel.y -= 16 * dt
        new = c.position + c.vel * dt
        for src, dst in (portals, portals[::-1]) if linked() else ():
            if src.wall == 'f':
                inside = new.y <= .55 and c.y >= .45 and c.vel.y <= 0 and \
                    ((new.x - src.x) / (PW / 2)) ** 2 + ((new.z - src.z) / (PH / 2)) ** 2 < 1
            else:
                loc = src.getRelativePoint(render, Point3(*new))
                inside = abs(loc.x) < PW / 2 and abs(loc.y) < PH / 2 and -.5 < loc.z < .55 \
                    and src.getRelativeVector(render, PVec3(*c.vel)).z < -.5
            if inside:
                v = src.getRelativeVector(render, PVec3(*c.vel))
                out = render.getRelativeVector(dst, PVec3(-v.x, v.y, -v.z))
                c.vel = Vec3(out.x, out.y, out.z)
                if dst.wall == 'f' and c.vel.length() < 6:
                    c.vel = Vec3(0, 6, 0)
                new = dst.position + dst.forward * .7
                SND['warp'].play()
                break
        for axis in (0, 2):
            if abs(new[axis]) > ROOM - .5:
                new[axis] = clamp(new[axis], -ROOM + .5, ROOM - .5)
                c.vel[axis] *= -.2
        socket = next((p for p in plates if abs(new.x - p.x) < 1.4 and abs(new.z - p.z) < 1.4), None)
        ground = .78 - .09 * socket.press if socket else .5
        if new.y <= ground and c.y >= .3 and abs(new.z) >= PIT - .3:
            new.y, c.vel.y = ground, 0
            c.vel *= max(0, 1 - 9 * dt)
            if socket:                               # гнездо притягивает груз
                new.x, new.z, c.vel = socket.x, socket.z, Vec3(0, 0, 0)
        c.position = new
        if c.y < -2:
            c.position, c.vel, c.hang = c.home, Vec3(0, 0, 0), bool(drop)
            SND['die'].play()


def use():
    global carry, timer, tool_i
    if editing:
        tool_i = (tool_i + 1) % len(TOOLS)
        return
    if not carry and switch_pos and distance(pos, switch_pos.position) < 2:
        timer = OPEN_TIME
        SND['press'].play()
        return
    if not carry and release and distance(pos, release.position) < 2:
        for c in cubes:
            c.hang = False
        SND['press'].play()
        return
    if carry:
        f = Vec3(sin(radians(yaw)), 0, cos(radians(yaw)))
        p = pos + f * 1.3
        drop_y = max(.5, carry.y)
        out = through((p.x, drop_y, p.z), .5, .8)    # отпустили в портале: груз выходит из второго
        if out:
            carry.position = Vec3(out.x, out.y, out.z)
            SND['warp'].play()
        else:
            carry.position = Vec3(clamp(p.x, -9.5, 9.5), drop_y, clamp(p.z, -9.5, 9.5))
        carry.vel = last_exit.forward * 6 if out and last_exit else Vec3(hvel.x, vy, hvel.z) + f * 1.5   # бросок: груз летит с твоей скоростью
        carry = None
    else:
        global grabbed
        if grabbed:                                  # поставить на ноги там, куда смотришь
            g, grabbed = grabbed, None
            out = through(g.raw, .5, .8)             # отпустил у портала: выходит из второго
            if out:
                g.position = Vec3(out.x, max(0, out.y - .7), out.z)
                g.facing = g.rotation_y = last_exit.rotation_y if last_exit else g.facing
                SND['warp'].play()
                g.knock()                            # пролетела сквозь портал: отключается
            g.fragile = g.y > .25                    # чтобы поставить целой, смотри чуть вниз
            g.vy, g.sight.enabled = -.1, True
            SND['press'].play()
            return
        near = [c for c in cubes if distance(pos, Vec3(c.x, 0, c.z)) < 2]
        close = [g for g in guards if not g.dead and distance(pos, g.position) < 2.2]
        if not near and close:
            grabbed = close[0]
            grabbed.say('active')
            SND['press'].play()
            return
        if near:
            carry = near[0]
            SND['press'].play()


def restart(n=None):
    global pos, yaw, pitch, vy, carry, won, pressed
    pos, yaw, pitch, vy, carry, won, pressed = Vec3(*START), 0.0, 0.0, 0.0, None, False, False
    for p in portals:
        p.wall, p.enabled = None, False
    global clock, editing
    if n is None and editing:                        # R в редакторе: играть
        editing, ghost.enabled, n = False, False, CUSTOM
    load_level(level if n is None else n)
    clock, fade.alpha = 0, 1
    progress['level'] = level
    save()
    refresh()


if TOUCH:
    if pad:
        for e, a in ((pad.base, 40), (pad.knob, 130), (pad.btn, 60)):
            e.color = color.rgba32(255, 255, 255, a)
        pad.btn.highlight_color = pad.btn.pressed_color = pad.btn.color
    for text, off, y, col, fn in (('1', .42, -.07, COLORS[0], lambda: shoot(0)),
                                  ('2', .24, -.07, COLORS[1], lambda: shoot(1)),
                                  ('E', .09, -.25, color.gray, use), ('R', .09, .4, color.gray, restart)):
        b = Button(text=text, y=y, scale=.11 if text != 'R' else .06, color=col)
        b.on_click, b.off = fn, off
        buttons.append(b)
else:
    mouse.locked = True


# ── редактор: один свой уровень в custom.json ──
CUSTOM = len(LEVELS)
CUSTOM_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'custom.json')
TOOLS = [('panels', 'панель'), ('sockets', 'гнездо'), ('cells', 'ячейка'), ('pads', 'батут')]
try:
    with open(CUSTOM_FILE) as fh:
        custom = json.load(fh)
except (OSError, ValueError):
    custom = {'panels': {}, 'sockets': [], 'cells': [], 'pads': []}
editing, tool_i = False, 0
ghost = box((0, -9, 0), (.4, .4, .4), col=color.cyan)
ghost.hide(BitMask32(0b110))
ghost.enabled = False


def build_custom():
    zones = {}
    for name, segs in custom['panels'].items():
        merged = []
        for k in sorted(segs):                        # соседние участки склеиваются
            a = -10 + 4 * k
            if merged and merged[-1][1] == a:
                merged[-1] = (merged[-1][0], a + 4)
            else:
                merged.append((a, a + 4))
        zones[name] = merged
    level_data = ('Мой уровень', zones, [(x, .5, z) for x, z in custom['cells']],
                  [tuple(p) for p in custom['sockets']])
    LEVELS[CUSTOM:] = [level_data]
    EXTRA[CUSTOM] = {'pads': [tuple(p) for p in custom['pads']]}


build_custom()


def aim_target():
    """Куда смотрит прицел: участок стены или клетка пола."""
    start, d = camera.world_position, camera.forward
    t, name = min(((sign * ROOM - start[axis]) / d[axis], n) for n, (axis, sign, _) in WALLS.items()
                  if d[axis] * sign > .001)
    if d.y < -.001 and -start.y / d.y < t:
        hit = start - d * (start.y / d.y)
        x, z = round(hit.x), round(hit.z)
        return ('floor', x, z) if abs(x) <= 9 and 4 <= abs(z) <= 9 else None
    hit = start + d * t
    if name == 'n' or not -.5 < hit.y < 4.5:
        return None
    return ('wall', name, int(clamp((hit[2 - WALLS[name][0]] + 10) // 4, 0, 4)))


def reload_editor():
    global pos, yaw, pitch
    keep = Vec3(*pos), yaw, pitch
    build_custom()
    try:
        with open(CUSTOM_FILE, 'w') as fh:
            json.dump(custom, fh)
    except OSError as e:
        print('уровень не сохранён:', e)
    restart(CUSTOM)
    pos, yaw, pitch = keep
    fade.alpha = 0


def edit(add):
    target, key = aim_target(), TOOLS[tool_i][0]
    if not target or (target[0] == 'wall') != (key == 'panels'):
        return SND['fail'].play()
    if key == 'panels':
        segs = custom['panels'].setdefault(target[1], [])
        if add and target[2] not in segs:
            segs.append(target[2])
        elif not add and target[2] in segs:
            segs.remove(target[2])
    else:
        spot = [target[1], target[2]]
        for k in ('sockets', 'cells', 'pads'):        # на клетке один предмет
            custom[k] = [p for p in custom[k] if list(p) != spot]
        if add:
            custom[key].append(spot)
    SND['press'].play()
    reload_editor()


def start_editor():
    global editing
    menu.enabled, editing = False, True
    if not TOUCH:
        mouse.locked = True
    restart(CUSTOM)


preview = Entity(enabled=False)
previews = {key: Entity(parent=preview) for key, _ in TOOLS}
panel_mark = Entity(parent=previews['panels'], model='quad', scale=(4, 4), color=color.rgba32(80, 220, 255, 110),
                    double_sided=True)
if not load_glb('button', 2, previews['sockets']):
    box((0, .08, 0), (1.5, .14, 1.5), HAZARD, parent=previews['sockets'])
if not load_glb('cube', 1, previews['cells'], bottom=True):
    box((0, .5, 0), (.8, .8, .8), CELL, parent=previews['cells'])
box((0, .06, 0), (1.6, .12, 1.6), HAZARD, parent=previews['pads'])
box((0, .14, 0), (1.1, .06, 1.1), col=rgb(80, 200, 255), parent=previews['pads'])
dots = [box((0, -9, 0), (.12, .12, .12), col=color.yellow, parent=preview) for _ in range(120)]


def show_preview(target):
    key = TOOLS[tool_i][0]
    for name, e in previews.items():
        e.enabled = bool(target) and name == key and (target[0] == 'wall') == (name == 'panels')
    if target and target[0] == 'wall':
        axis, sign, rot = WALLS[target[1]]
        at = [0, 2, 0]
        at[axis], at[2 - axis] = sign * (ROOM - .06), -8 + 4 * target[2]
        panel_mark.position, panel_mark.rotation_y = Vec3(*at), rot + 180
    elif target:
        previews[key].position = (target[1], 0, target[2])
    spots = [tuple(p) for p in custom['pads']]
    if key == 'pads' and target and target[0] == 'floor':
        spots.append((target[1], target[2]))
    arc = []
    for x, z in spots:                               # та же формула, что и у настоящего прыжка
        side = 1 if z < 0 else -1
        arc += [(x, 12 * t - 8 * t * t, z + side * 5 * t) for t in (i * .1 for i in range(1, 16))]
    for i, dot in enumerate(dots):
        dot.enabled = i < len(arc) and abs(arc[i][2]) < 9.8
        if dot.enabled:
            dot.position = arc[i]


def update_editor(dt):
    global pos
    look()
    f, r = held_keys['w'] - held_keys['s'], held_keys['d'] - held_keys['a']
    a = radians(yaw)
    new = pos + Vec3(sin(a) * f + cos(a) * r, 0, cos(a) * f - sin(a) * r) * 6 * dt
    pos = Vec3(clamp(new.x, -9.5, 9.5), 0, clamp(new.z, -9.5, 9.5))
    place_camera()
    target = aim_target()
    ghost.enabled = bool(target and target[0] == 'floor' and TOOLS[tool_i][0] != 'panels')
    if ghost.enabled:
        ghost.position = (target[1], .2, target[2])
    ghost.enabled = False
    show_preview(target)
    msg.text = f'РЕДАКТОР: {TOOLS[tool_i][1]}   1 поставить, 2 убрать, E другой предмет, R играть'


hurt = Entity(parent=camera.ui, model='quad', scale=(4, 2), color=color.red, alpha=0, z=1)
clock = 0.0
fade = Entity(parent=camera.ui, model='quad', scale=(4, 2), color=color.black, z=-1)
menu = Entity(parent=camera.ui, z=-2, enabled=False)


def pick(n):
    global editing
    menu.enabled, editing = False, False
    if ghost: ghost.enabled = False
    if not TOUCH:
        mouse.locked = True
    restart(n)


def open_maps():
    import sys
    save()
    os.execv(sys.executable, [sys.executable, os.path.join(HERE, 'portal_maps.py')])


def toggle_menu():
    if menu.enabled:
        menu.enabled = False
        if not TOUCH:
            mouse.locked = True
        return
    for c in list(menu.children):
        destroy(c)
    menu.enabled = True
    mouse.locked = False
    for i, lv in enumerate(LEVELS):
        best = progress['best'].get(str(i))
        b = Button(parent=menu, text=f'{i + 1}. {lv[0]}' + (f'  {best:.0f} с' if best else ''),
                   scale=(.6, .05), x=-.31 if i < 10 else .31, y=.3 - i % 10 * .056, color=color.rgba32(40, 46, 60, 235))
        b.on_click = Func(pick, i)
    b = Button(parent=menu, text='Редактор уровня', scale=(.6, .05), x=.31, y=.3 - len(LEVELS) % 10 * .056,
               color=color.rgba32(120, 70, 20, 235))
    b.on_click = start_editor
    if os.path.isdir(os.path.join(HERE, 'portal_data', 'maps')):
        b = Button(parent=menu, text='Карты Portal', scale=(.6, .065), x=b.x, y=b.y - .072,
                   color=color.rgba32(30, 90, 120, 235))
        b.on_click = open_maps


def sparks(p, col):
    for _ in range(10):
        e = box(tuple(p.position + Vec3(0, random.uniform(-1.4, 1.4), 0)), (.07, .07, .07), col=col)
        e.animate_position(e.position + p.forward * random.uniform(.3, 1) +
                           Vec3(0, random.uniform(-.7, .7), 0), duration=.4)
        destroy(e, delay=.42)


if TOUCH:
    b = Button(text='M', y=.4, scale=.06, color=color.gray)
    b.on_click, b.off = toggle_menu, .18
    buttons.append(b)


body = Entity()
if not load_glb('player', 1.75, body):
    body.enabled = False
body.hide(BitMask32.bit(0))


def layout():                                        # кнопки прижаты к правому краю при любой ширине
    right = window.aspect_ratio / 2
    for b in buttons:
        b.x = right - b.off
    if pad:
        pad.btn.x = right - .24


def place_camera():
    if body.enabled:
        body.position, body.rotation_y = pos, yaw
    for c in cams:                                   # у камер порталов свой объектив с дальней ближней плоскостью,
        lens = base.cam.node().getLens().makeCopy()  # иначе детали моделей «плывут» из-за точности глубины
        lens.setNearFar(.1, 300)
        c.node().setLens(lens)
    close = linked() and any(distance(pos + Vec3(0, EYE, 0), p.position) < 1.5 for p in portals)
    camera.clip_plane_near = .005 if close else .02
    camera.position = pos + Vec3(0, EYE, 0)
    camera.rotation = (pitch, yaw, 0)
    if linked():
        for i in range(2):
            cams[i].setPos(base.cam.getPos(portals[i]))
            cams[i].setQuat(base.cam.getQuat(portals[i]))


def opening(p, at):
    loc = p.getRelativePoint(render, Point3(*at))
    return abs(loc.x) < PW / 2 - .1 and -PH / 2 - .1 <= loc.y < PH / 2 - EYE, loc


class Multitouch:
    """События касаний XInput2 напрямую из libXi. Нужен режим Direct touch в Termux:X11."""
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
        mask = XIEventMask(1, len(bits), bits)        # 1 = все основные устройства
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


fingers, multi, multi_used = {}, None, False


def touch_event(kind, ident, x, y):
    global multi_used, yaw, pitch
    if not multi_used:
        multi_used = True
        if pad:
            pad.ignore = True                         # старый однопальцевый джойстик выключается
    if kind == 18:                                    # палец коснулся
        hit = None
        pool = [*(c for c in menu.children), buttons[-1]] if menu.enabled else [*buttons, *([pad.btn] if pad else [])]
        for b in pool:
            if abs(x - b.x) < b.scale_x / 2 + .01 and abs(y - b.y) < b.scale_y / 2 + .01:
                hit = b
                break
        role = 'jump' if pad and hit == pad.btn else 'button' if hit else 'none' if menu.enabled else \
            'move' if x < 0 else 'look'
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
        if drag and last_touch:
            yaw += (mouse.x - last_touch[0]) * 150
            pitch -= (mouse.y - last_touch[1]) * 150
        last_touch = (mouse.x, mouse.y) if drag else None
    pitch = clamp(pitch, -85, 85)


def move_player(dt):
    global pos, yaw, vy, launch, carry, hvel, align, shake
    f, r = held_keys['w'] - held_keys['s'], held_keys['d'] - held_keys['a']
    a = radians(yaw)
    move = Vec3(sin(a) * f + cos(a) * r, 0, cos(a) * f - sin(a) * r)
    wish = move.normalized() if move.length() > 0 else Vec3(0, 0, 0)
    if pos.y == 0:
        hvel = wish * 5
    else:                                             # в воздухе скорость сохраняется
        speed = hvel.length()
        if wish.length():
            hvel += wish * 14 * dt
            if hvel.length() > max(speed, 5):
                hvel = hvel.normalized() * max(speed, 5)
        elif speed <= 5:
            hvel *= max(0, 1 - 6 * dt)
    move = hvel * dt
    if pos.y == 0 and held_keys['space']:
        vy = 6
    if pos.y == 0 and any(distance(pos, Vec3(x, 0, z)) < .8 for x, z in pads):
        vy, launch = 12, 1 if pos.z < 0 else -1
        SND['warp'].play()
    if launch:
        move.z = launch * 5 * dt                    # батут сам несёт через пропасть
    if pos.y == 0 and any(distance(pos, Vec3(x, 0, z)) < .8 for x, z in jumps):
        vy, hvel, move = 17, Vec3(0, 0, 0), Vec3(0, 0, 0)
        SND['warp'].play()
    vy -= 16 * dt
    new = pos + move + Vec3(0, vy * dt, 0)
    if field_z is not None and (pos.z - field_z) * (new.z - field_z) < 0:
        for p in portals:
            p.wall, p.enabled = None, False
        refresh()
        SND['fail'].play()
        if carry:
            carry.position, carry = carry.home, None
    if linked() and pos.y >= 0 and new.y <= 0:        # провалиться в напольный портал
        for src, dst in (portals, portals[::-1]):
            if src.wall == 'f' and ((new.x - src.x) / (PW / 2)) ** 2 + ((new.z - src.z) / (PH / 2)) ** 2 < 1:
                return fling(dst, max(-vy, 6))
    if pos.y >= 0 and new.y <= 0 and abs(new.z) >= PIT - .1:
        if vy < -9:
            shake = min(1, -vy / 18)
        new.y, vy, launch = 0, 0, 0
    if new.y < -.3 and abs(new.z) > PIT - .2:        # под пол не зайти
        new.z = (PIT - .2) * (1 if new.z > 0 else -1)

    if linked():
        for src, dst in (portals, portals[::-1]):
            if src.wall not in WALLS:
                continue
            inside, loc = opening(src, new)
            if inside and loc.z < CROSS and src.getRelativeVector(render, PVec3(*move)).z < 0:
                if dst.wall not in WALLS:
                    return fling(dst, max(hvel.length(), 8))
                out = render.getRelativePoint(dst, Point3(-loc.x, loc.y, CROSS * 2 - loc.z))
                pos = Vec3(out.x, out.y, out.z)
                turn = dst.rotation_y - src.rotation_y + 180
                yaw += turn
                a = radians(turn)
                hvel = Vec3(hvel.x * cos(a) + hvel.z * sin(a), 0, hvel.z * cos(a) - hvel.x * sin(a))
                SND['warp'].play()
                return

    lim = ROOM - RADIUS
    for axis in (0, 2):
        if abs(new[axis]) > lim:
            through = linked() and any(
                WALLS[p.wall][0] == axis and WALLS[p.wall][1] * new[axis] > 0 and opening(p, new)[0]
                for p in portals if p.wall in WALLS)
            if not through:
                new[axis] = lim if new[axis] > 0 else -lim
    pos = new


def next_level(done_level):
    if won and level == done_level and level + 1 < CUSTOM:                  # не перескакивать, если уже перезапустили
        restart(level + 1)


def animate(dt):
    global door_open, recoil
    for p in portals:
        p.vis.scale = lerp(p.vis.scale, Vec3(1, 1, 1), min(1, dt * 12))
    door_open = lerp(door_open, 1 if pressed else 0, min(1, dt * 3))
    if leaves_3d:
        for node, home, side in leaves_3d:
            node.setPos(door_model, home + PVec3(side * 1.35 * door_open, 0, 0))
    elif door_model:
        door_model.y = 3 * door_open
    recoil = max(0, recoil - dt * 5)
    walking = 1 if (held_keys['w'] or held_keys['s'] or held_keys['a'] or held_keys['d']) and pos.y == 0 else 0
    bob = sin(time.time() * 9) * .006 * walking
    gun.position = (GUN_HOME.x, GUN_HOME.y + bob + recoil * .012, GUN_HOME.z - recoil * .05)
    gun.rotation_x = -3 - recoil * 9


def fling(dst, speed):
    """Вылет из портала по его нормали с той скоростью, с которой вошли."""
    global pos, yaw, vy, hvel, align, carry
    if dst.wall == 'f':
        pos, vy, hvel = Vec3(dst.x, .05, dst.z), speed, Vec3(0, 0, 0)
    else:
        n = dst.forward
        pos = dst.position + n * .5 - Vec3(0, EYE if n.y < .1 else EYE * .6, 0)
        pos.y = max(.05, pos.y)
        hvel, vy, yaw = Vec3(n.x, 0, n.z) * speed, n.y * speed, dst.rotation_y
        align = True                                 # камера плавно выравнивается
    SND['warp'].play()


def update():
    global pos, vy, pressed, won, carry, timer
    dt = min(time.dt, .05)
    layout()
    if multi:
        poll_touch()
    fade.alpha = max(0, fade.alpha - dt * 2.5)
    if menu.enabled:
        return
    global clock
    if not won:
        clock += dt
    preview.enabled = editing
    if editing:
        return update_editor(dt)
    update_movers(dt)
    animate_portals()
    if beam:
        global charge
        charge = max(0, charge - dt)
        trace_beam()
    global pitch, align, shake
    look()
    if align:
        pitch = lerp(pitch, 0, min(1, dt * 6))
        align = abs(pitch) > 1
    goo.texture_offset += Vec2(.03, .02) * dt
    if not won:
        move_player(dt)
    if pos.y < -3:                                   # упал в жижу
        SND['die'].play()
        pos, vy = Vec3(*START), 0
        if carry:
            carry.position, carry = carry.home, None
    place_camera()
    shake = max(0, shake - dt * 3)
    camera.rotation_z = sin(time.time() * 45) * shake * 2.5
    WIND.setVolume(clamp((Vec3(hvel.x, vy, hvel.z).length() - 7) / 12, 0, 1) if pos.y else 0)

    if carry:
        held = camera.world_position + camera.forward * 1.3 + Vec3(0, -.45, 0)
        carry.position = held                        # не телепортируется: дальняя часть видна из второго портала
        carry.rotation_y = yaw
    fly_cells(dt)
    if not won:
        update_guards(dt)
    update_ghost()
    done = 0
    for p in plates:
        on = any(c is not carry and distance(c.position, Vec3(p.x, .5, p.z)) < 1 for c in cubes)
        done += on
        p.press = lerp(p.press, 1 if on else 0, min(1, dt * 8))
        if p.top:
            p.top['top'].move((0, -.09 * p.press, 0))
        p.cap.color = color.green if on else color.red
    if switch_pos:
        if not won:
            timer = max(0, timer - dt)
        switch_pos.lamp.color = color.green if timer else color.red
    now = done == len(plates) and (not switch_pos or timer > 0) and (not beam or lit) and all(g.dead for g in guards)
    if now != pressed:
        pressed = now
        lamp.color = color.green if now else color.red
        SND['door'].play()
    animate(dt)
    for side, leaf in zip((-1, 1), leaves):
        leaf.x = lerp(leaf.x, side * (1.6 if pressed else .575), dt * 4)

    if pressed and not won and pos.z > 9.6 and abs(pos.x) < 1.1:
        won = True
        SND['win'].play()
        key = str(level)
        progress['best'][key] = min(clock, progress['best'].get(key, 1e9))
        save()
        if level + 1 < CUSTOM:
            invoke(next_level, level, delay=1.5)
    title = f'{level + 1}/{len(LEVELS)} «{LEVELS[level][0]}»'
    if won:
        hint = 'пройдено!' if level != CUSTOM - 1 else 'все уровни пройдены!'
    elif switch_pos:
        hint = f'дверь открыта ещё {timer:.0f} с' if pressed else 'нажми E у переключателя'
    elif pressed:
        hint = 'дверь открыта'
    else:
        hint = f'заряжено гнёзд {done}/{len(plates)}'
    if drop and not pressed:
        hint = 'портал под грузом и на наклонной панели, затем E у стойки'
    if guards and not pressed:
        left = sum(not g.dead for g in guards)
        hint = f'дозорных: {left}. Зайди со спины, брось груз или открой портал под ним'
    if beam and not pressed:
        hint = 'проведи луч в приёмник через порталы'
    if mover and not pressed:
        hint = 'поставь портал на ездящую панель и лови момент'
    elif screen_z is not None and not pressed:
        hint = 'экран режет луч: поверни его кубом (E) в портал'
    elif pads and not pressed:
        hint = 'батут перенесёт через пропасть'
    if high and pos.z < PIT:
        hint = 'портал на пол и на верхнюю панель, потом прыгай с оранжевого батута'
    if multi_used and clock < 4:
        hint = f'мультитач: пальцев {len(fingers)}'
    msg.text = f'{title}: {hint}   {clock:.0f} с'


def input(key):
    if key == 'm':
        toggle_menu()
    if menu.enabled:
        return
    if key == 'r':
        restart()
    if key == 'n':
        restart(level + 1)              # пропустить уровень
    if TOUCH:
        return
    if key == 'left mouse down': shoot(0)
    elif key == 'right mouse down': shoot(1)
    elif key == 'e': use()
    elif key == 'escape': mouse.locked = not mouse.locked


restart(min(progress['level'], CUSTOM))
if TOUCH:
    try:
        multi = Multitouch()
    except Exception as e:
        print('мультитач недоступен:', e)
place_camera()
app.run()
