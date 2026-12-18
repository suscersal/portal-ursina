"""Карты Portal в Ursina: чанки, lightmap, прозрачность, брашевые сущности, быстрая коллизия.

    from portal_loader import load_portal_map, list_maps, cast
    world, spawn = load_portal_map('testchmb_a_07')
    каждый кадр:   world.stream(pos)  и  world.tick(pos, dt)
    столкновения:  cast(world, origin, direction, dist) -> None | Hit(point, normal, distance)

    world.entities            все сущности карты (dict: classname, targetname, pos, rot, model, kv, ...)
    world.by_class['prop_portal']   то же по classname
    world.brush_entities[N]   Entity брашевой сущности (.src - её dict); func_door* открываются при приближении
    world.show_markers(True)  цветные кубы на интересных сущностях (отладка)
    world.props_by_name['elev_doors'][0].play('open')   пропсы из models/*.glb (нужен models.json от конвертера)

Что делает:
  * геометрия режется на чанки CHUNK м: камера отсекает невидимые, далёкие (> VIEW) скрываются;
  * коллизия строится лениво мелкими ячейками CELL м только рядом с игроком;
  * cast() - КОРОТКИЙ отрезок вместо бесконечного луча ursina.raycast (тот давал ~1 мс на луч и валил FPS);
  * разбор OBJ кэшируется в maps/<имя>/chunks.pkl.
lightmaps=False - без lightmap-шейдера (если картинка розовая/чёрная).
"""
import builtins
import json
import os
import pickle
import time as _t
from array import array
from math import floor, cos, sin, radians
from pathlib import Path
from panda3d.core import loadPrcFileData
loadPrcFileData('', 'notify-level-collide fatal')
from panda3d.core import (BitMask32, CollisionHandlerQueue, CollisionNode, CollisionPolygon,
                          CollisionSegment, CollisionTraverser, Point3, TransparencyAttrib)
from ursina import Entity, Mesh, Texture, Shader, Vec3, Vec4, color

CHUNK = float(os.environ.get('PORTAL_CHUNK', '40'))     # размер чанка рендера, м (больше - меньше чанков и draw call'ов)
VIEW = float(os.environ.get('PORTAL_VIEW', '100'))     # дальше чанки скрываются (меньше - больше fps)
CELL = 2.5                   # размер ячейки коллизии, м
COL_R = 4.5                  # коллизия строится в этом радиусе от игрока
COL_KEEP = 8.0               # ...и снимается дальше этого
UNIT = 0.03                  # м на единицу Source (= --scale конвертера; для speed/lip дверей)
MASK = BitMask32.bit(5)      # маска коллизии карты
NO_COLLIDE = ('lights_', 'signage_', 'clock', 'dev_', 'effects_', 'sprites', 'tools')
SOLID_BRUSH = ('func_brush', 'func_tracktrain', 'func_breakable_surf', 'func_breakable')              # двери проходимы: логики открытия нет
MARKER_CLASSES = ('info_player', 'weapon_', 'prop_portal', 'prop_dynamic', 'prop_physics', 'prop_floor',
                  'prop_button', 'prop_weighted', 'prop_testchamber', 'prop_laser', 'prop_energy',
                  'prop_tractor', 'prop_wall', 'prop_under', 'npc_', 'item_', 'env_portal', 'point_laser')
BOTH_SIDES = True            # стекло/окна: коллизия с обеих сторон (это тонкие плоскости)
PROP_YAW_FIX = {'round_elevator': -90.0, 'door_01_lftdoor': -90.0, 'door_01_rtdoor': -90.0}   # подстрока имени модели -> поправка к повороту по Y, градусы (лифт: проём смотрел поперёк)
PROP_R = float(os.environ.get('PORTAL_PROP', '35'))                  # пропсы создаются/показываются в этом радиусе от игрока
MIN_AREA2 = 5e-4             # треугольники мельче (длина векторного произведения) в коллизию не идут: Panda ругается на них
CACHE_VER = 8
# запасной список (если в map.json нет флага np от конвертера): в этих материалах портал не ставится
NOPORTAL_WORDS = ('glass', 'grate', 'light', 'signage', 'dev_', 'props_', 'slides', 'objects_', 'liquid', 'hull',
                  '_bts_', 'models_', 'door', 'vista', 'window', 'vent', 'track', 'truss', 'lift', 'stair',
                  'beam', 'duct', 'clock', 'hazard')
NOPORTAL_ALWAYS = ('glass', 'grate', 'lights_', 'signage', 'liquid', 'door', 'vent', 'track', 'truss', 'stair', 'dev_',
                   'slides', 'clock', 'models_')
MAX_CELLS = 600              # один треугольник коллизии кладётся максимум в столько ячеек

_VERT = '''
#version 140
uniform mat4 p3d_ModelViewProjectionMatrix;
in vec4 p3d_Vertex;
in vec2 p3d_MultiTexCoord0;
in vec4 p3d_Color;
out vec2 uv;
out vec2 uv2;
void main() {
    gl_Position = p3d_ModelViewProjectionMatrix * p3d_Vertex;
    uv = p3d_MultiTexCoord0;
    uv2 = p3d_Color.rg;
}
'''
_FRAG = '''
#version 140
uniform sampler2D p3d_Texture0;
uniform sampler2D lightmap;
uniform float use_lm;
uniform float has_tex;
uniform float alpha_cut;
uniform vec4 flat_color;
in vec2 uv;
in vec2 uv2;
out vec4 fragColor;
void main() {
    vec4 c = has_tex > 0.5 ? texture(p3d_Texture0, uv) : flat_color;
    if (c.a < alpha_cut) discard;
    vec3 l = use_lm > 0.5 ? texture(lightmap, uv2).rgb * 2.0 : vec3(1.0);
    fragColor = vec4(c.rgb * l, c.a);
}
'''
_SHADER = None
_WHITE = None
_tex = {}


def _data_root(root=None):
    """Папка с данными конвертера: portal_data/ рядом с файлом (если есть), иначе сам каталог файла."""
    if root:
        return Path(root)
    here = Path(__file__).parent
    return here / 'portal_data' if (here / 'portal_data').is_dir() else here


def list_maps(root=None):
    root = _data_root(root)
    return sorted(p.parent.name for p in (root / 'maps').glob('*/map.json'))


# ───────────────────────── быстрые столкновения ─────────────────────────
class Hit:
    __slots__ = ('point', 'normal', 'distance', 'noportal', 'grate')


_caster = None


def cast(world, origin, direction, dist):
    """Отрезок origin -> origin+direction*dist по коллизии карты. direction - единичный."""
    global _caster
    if _caster is None:
        seg = CollisionSegment()
        node = CollisionNode('seg')
        node.addSolid(seg)
        node.setFromCollideMask(MASK)
        node.setIntoCollideMask(BitMask32.allOff())
        trav, q = CollisionTraverser(), CollisionHandlerQueue()
        trav.addCollider(builtins.render.attachNewNode(node), q)
        _caster = (seg, trav, q)
    seg, trav, q = _caster
    seg.setPointA(Point3(origin[0], origin[1], origin[2]))
    seg.setPointB(Point3(origin[0] + direction[0] * dist, origin[1] + direction[1] * dist,
                         origin[2] + direction[2] * dist))
    trav.traverse(world)
    if not q.getNumEntries():
        return None
    q.sortEntries()
    e = q.getEntry(0)
    p, n = e.getSurfacePoint(builtins.render), e.getSurfaceNormal(builtins.render)
    h = Hit()
    h.point, h.normal = Vec3(p[0], p[1], p[2]), Vec3(n[0], n[1], n[2])
    h.distance = (h.point - Vec3(origin[0], origin[1], origin[2])).length()
    nm = e.getIntoNode().getName()
    h.noportal = nm[:2] == 'np'      # поверхность, на которую нельзя ставить портал
    h.grate = nm[:2] == 'gr'         # решётка: стрелять порталом сквозь неё можно
    return h


# ───────────────────────── разбор и кэш ─────────────────────────
def _parse(path):
    """OBJ -> (треугольники [((v,uv)*3)], lightmap-uv по вершинам). v в порядке OBJ."""
    V, LM, T, tris = [], [], [], []
    for line in Path(path).read_text().splitlines():
        c = line[:2]
        if c == 'v ':
            a = line.split()
            V.append((float(a[1]), float(a[2]), float(a[3])))
            LM.append((float(a[4]), float(a[5])) if len(a) >= 6 else None)
        elif c == 'vt':
            a = line.split()
            T.append((float(a[1]), float(a[2])))
        elif c == 'f ':
            idx = []
            for t in line.split()[1:]:
                p = t.split('/')
                vi = int(p[0]) - 1
                idx.append((vi, int(p[1]) - 1 if len(p) > 1 and p[1] else vi))
            for i in range(1, len(idx) - 1):
                tris.append((idx[0], idx[i], idx[i + 1]))
    return V, LM, T, tris


def _noportal(p):
    """На эту часть (материал) нельзя ставить порталы: флаг SURF_NOPORTAL от конвертера (np) плюс стекло, решётки,
    лампы и т.п. по имени (у них флага нет, но в игре портал туда не встаёт). Без флага в map.json - по списку слов."""
    t = (p.get('texture') or '').lower()
    if 'np' in p:
        return bool(p['np']) or not t or any(w in t for w in NOPORTAL_ALWAYS)
    return not t or any(w in t for w in NOPORTAL_WORDS)


def _add_part(p, solid, groups, coll, cell_of=None, coll_np=None, coll_gr=None):
    """Раскладывает части по группам рендера и ячейкам коллизии. cell_of=None - без разбиения на чанки.
    Треугольник коллизии попадает во ВСЕ ячейки, которые он задевает (большие панели стекла до 15 м
    иначе пропадали: ячейка строится только рядом с игроком, а центр огромного треугольника далеко)."""
    V, LM, T, tris = _parse(p['_path'])
    if not tris:
        return
    use_lm = LM[0] is not None
    grate = 'grate' in (p.get('texture') or '').lower()
    target = coll_gr if (coll_gr is not None and grate) else coll_np if (coll_np is not None and _noportal(p)) else coll
    both = BOTH_SIDES and (p['alpha'] in ('glass', 'blend') or 'glass' in (p.get('texture') or '').lower())
    for (a, ta), (b, tb), (c, tc) in tris:
        va, vb, vc = V[a], V[b], V[c]
        cx, cy, cz = ((va[0] + vb[0] + vc[0]) / 3, (va[1] + vb[1] + vc[1]) / 3, (va[2] + vb[2] + vc[2]) / 3)
        key = (int(floor(cx / CHUNK)), int(floor(cy / CHUNK)), int(floor(cz / CHUNK))) if cell_of else (0, 0, 0)
        g = groups.setdefault((key, p['texture'], p['alpha'], use_lm), (array('f'), array('f'), array('f')))
        for v in (va, vb, vc):
            g[0].extend(v)
        for t in (T[ta], T[tb], T[tc]) if T else ((0.0, 0.0),) * 3:
            g[1].extend(t)
        if use_lm:
            for i in (a, b, c):
                g[2].extend(LM[i])
        ux, uy, uz = vb[0] - va[0], vb[1] - va[1], vb[2] - va[2]
        wx, wy, wz = vc[0] - va[0], vc[1] - va[1], vc[2] - va[2]
        crx, cry, crz = uy * wz - uz * wy, uz * wx - ux * wz, ux * wy - uy * wx
        if solid and (crx * crx + cry * cry + crz * crz) > MIN_AREA2 * MIN_AREA2:
            _tri_to_cells(target, va, vb, vc, both)


def _tri_to_cells(target, va, vb, vc, both=False):
    """Треугольник коллизии - во ВСЕ ячейки, которые он задевает."""
    lo = [int(floor(min(va[i], vb[i], vc[i]) / CELL)) for i in range(3)]
    hi = [int(floor(max(va[i], vb[i], vc[i]) / CELL)) for i in range(3)]
    if (hi[0] - lo[0] + 1) * (hi[1] - lo[1] + 1) * (hi[2] - lo[2] + 1) > MAX_CELLS:
        c = [(va[i] + vb[i] + vc[i]) / 3 for i in range(3)]
        lo = hi = [int(floor(c[i] / CELL)) for i in range(3)]
    for i in range(lo[0], hi[0] + 1):
        for j in range(lo[1], hi[1] + 1):
            for k in range(lo[2], hi[2] + 1):
                arr = target.get((i, j, k))
                if arr is None:
                    arr = target[(i, j, k)] = array('f')
                for v in (va, vb, vc):
                    arr.extend(v)
                if both:                                                 # обратная сторона
                    for v in (va, vc, vb):
                        arr.extend(v)


def _add_clip(flat, target, both=True):
    """Невидимая коллизия из BSP (клипы, платформы без граней): плоский список x y z, по 9 чисел на треугольник."""
    for i in range(0, len(flat) - 8, 9):
        va, vb, vc = tuple(flat[i:i + 3]), tuple(flat[i + 3:i + 6]), tuple(flat[i + 6:i + 9])
        ux, uy, uz = vb[0] - va[0], vb[1] - va[1], vb[2] - va[2]
        wx, wy, wz = vc[0] - va[0], vc[1] - va[1], vc[2] - va[2]
        crx, cry, crz = uy * wz - uz * wy, uz * wx - ux * wz, ux * wy - uy * wx
        if crx * crx + cry * cry + crz * crz > MIN_AREA2 * MIN_AREA2:
            _tri_to_cells(target, va, vb, vc, both)


def _brush_base(src):
    """Где стоит браш-сущность. Если у неё есть origin-браш, геометрия в map.json лежит ЛОКАЛЬНО вокруг нуля
    (границы bounds около нуля, а pos далеко) - тогда holder надо ставить в pos, иначе окна, решётки и платформы
    окажутся в нуле карты. Если геометрия мировая - позиция нулевая."""
    if not src or not src.get('pos') or not src.get('bounds'):
        return Vec3(0, 0, 0)
    b, p = src['bounds'], Vec3(*src['pos'])
    c = Vec3(*[(b[0][i] + b[1][i]) / 2 for i in range(3)])
    return p if c.length() < (c - p).length() else Vec3(0, 0, 0)


def _is_solid(p):
    m = p['model'].split('/')[-1]
    return not any(s in m for s in NO_COLLIDE) and (bool(p['texture']) or p.get('alpha') == 'glass')


def _world_data(d, meta):
    cache = d / 'chunks.pkl'
    stamp = (CACHE_VER, CHUNK, CELL, (d / 'map.json').stat().st_mtime)
    try:
        with open(cache, 'rb') as fh:
            st, data = pickle.load(fh)
        if st == stamp:
            return data
    except Exception:
        pass
    groups, coll, coll_np, coll_gr = {}, {}, {}, {}
    for p in meta['parts']:
        p = dict(p, _path=d / (p['model'] + '.obj'), alpha=p.get('alpha'))
        _add_part(p, _is_solid(p), groups, coll, cell_of=True, coll_np=coll_np, coll_gr=coll_gr)
    _add_clip(meta.get('clip', {}).get('0', []), coll_np)             # playerclip мира
    data = ([(k, g) for k, g in groups.items()], coll, coll_np, coll_gr)
    try:
        with open(cache, 'wb') as fh:
            pickle.dump((stamp, data), fh, protocol=4)
    except Exception:
        pass
    return data


# ───────────────────────── мир ─────────────────────────
def _texture(root, name):
    if name not in _tex:
        _tex[name] = Texture(root / 'textures' / name)
    return _tex[name]


def _mesh(g, use_lm):
    v, u, l = g
    verts = [(v[i], v[i + 1], v[i + 2]) for i in range(0, len(v), 3)]
    uvs = [(u[i], u[i + 1]) for i in range(0, len(u), 2)]
    cols = [(l[i], l[i + 1], 0.0, 1.0) for i in range(0, len(l), 2)] if use_lm else None
    return Mesh(vertices=verts, uvs=uvs, colors=cols, mode='triangle', static=True)


def _entity(parent, root, g, tex_name, alpha, use_lm, lm_tex, double_sided=True):
    tex = _texture(root, tex_name) if tex_name else None
    e = Entity(parent=parent, model=_mesh(g, use_lm), texture=tex, double_sided=double_sided, shader=_SHADER)
    e.set_shader_input('lightmap', lm_tex if (use_lm and lm_tex) else _WHITE)
    e.set_shader_input('use_lm', 1.0 if (use_lm and lm_tex) else 0.0)
    e.set_shader_input('has_tex', 1.0 if tex else 0.0)
    e.set_shader_input('alpha_cut', 0.5 if alpha == 'test' else 0.0)
    e.set_shader_input('flat_color', Vec4(.6, .75, .9, .3) if alpha == 'glass' else Vec4(.5, .5, .5, 1))
    if alpha in ('blend', 'glass'):
        e.setTransparency(TransparencyAttrib.M_alpha)
    return e


def _col_node(parent, arr, name):
    node = CollisionNode(name)
    node.setIntoCollideMask(MASK)
    node.setFromCollideMask(BitMask32.allOff())
    for i in range(0, len(arr), 9):
        node.addSolid(CollisionPolygon(Point3(arr[i], arr[i + 1], arr[i + 2]),
                                       Point3(arr[i + 3], arr[i + 4], arr[i + 5]),
                                       Point3(arr[i + 6], arr[i + 7], arr[i + 8])))
    return parent.attachNewNode(node)


class Chunk:
    __slots__ = ('node', 'lo', 'hi', 'shown')

    def __init__(self, node, lo, hi):
        self.node, self.lo, self.hi, self.shown = node, lo, hi, True

    def dist(self, p):
        dx = max(self.lo[0] - p[0], 0, p[0] - self.hi[0])
        dy = max(self.lo[1] - p[1], 0, p[1] - self.hi[1])
        dz = max(self.lo[2] - p[2], 0, p[2] - self.hi[2])
        return (dx * dx + dy * dy + dz * dz) ** .5


class Prop:
    """Модель-проп (prop_static / prop_dynamic ...): создаётся лениво, когда игрок рядом."""
    __slots__ = ('src', 'info', 'pos', 'holder', 'actor', 'shown', 'failed', 'opened', 'model')

    def __init__(self, src, info):
        self.src, self.info, self.pos = src, info, tuple(src['pos'])
        self.holder, self.actor, self.shown, self.failed, self.opened, self.model = None, None, False, False, False, None

    def fix_pose(self, name):
        """Каждая анимация задаёт корень по-своему: подбираем поворот Actor так, чтобы поза совпала с bind."""
        if self.actor is not None and self.model is not None:
            q = _anim_fix(self.model, f"{self.info['file']}:{name}", name)
            if q is not None:
                self.actor.setQuat(q)
            else:
                self.actor.clearTransform()

    def anims(self):
        return list(self.actor.getAnimNames()) if self.actor else list(self.info.get('anims', []))

    def play(self, name, loop=False):
        if self.actor and name in self.actor.getAnimNames():
            self.fix_pose(name)
            (self.actor.loop if loop else self.actor.play)(name)
            return True
        return False


_glb_cache = {}


def _load_glb(path):
    if path not in _glb_cache:
        import gltf
        from panda3d.core import Filename, NodePath
        _glb_cache[path] = NodePath(gltf.load_model(Filename.fromOsSpecific(str(path))))
    return _glb_cache[path]


_anim_fix_cache = {}


def _anim_fix(model, key, anim):
    """У моделей из mdl2glb ориентация корня в позах анимации отличается от bind-позы (двери лифта стояли
    повёрнутыми на 90° к проёму). Возвращает кватернион поправки для Actor: net(anim) * C = net(bind)."""
    if key in _anim_fix_cache:
        return _anim_fix_cache[key]
    C = None
    try:
        from direct.actor.Actor import Actor
        from panda3d.core import Quat
        a = Actor(model)
        joints = a.getJoints()
        jn = next((x.getName() for x in joints if x.getName() == 'Root'), joints[0].getName() if joints else None)
        if jn and anim:
            ex = a.exposeJoint(None, 'modelRoot', jn)
            a.update(0)
            qb = Quat(ex.getQuat(a))                     # корень в bind-позе
            a.pose(anim, 0)
            a.update(0)
            qa = Quat(ex.getQuat(a))                     # корень в позе анимации
            c = Quat(qa)
            c.invertInPlace()
            c = c * qb                                   # net(anim) * C = net(bind)
            if abs(abs(c.getW()) - 1) > 1e-3:           # поправка нужна, если она не единичная
                C = c
        a.cleanup()
        a.removeNode()
    except Exception as ex:
        print('поправка анимации не вычислена:', key, ex)
    _anim_fix_cache[key] = C
    return C


class World(Entity):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.chunks, self._i = [], 0
        self.col, self.col_np, self.col_gr, self.col_nodes, self._cell, self._pending = {}, {}, {}, {}, None, []
        self.noportal_volumes = []
        self.colroot = self.attachNewNode('cols')
        self.brush_entities, self.doors, self.entities, self.by_class = {}, [], [], {}
        self._markers, self._colvis = None, False
        self.props, self.props_by_name, self._pi, self._root, self.pdoors = [], {}, 0, None, []

    # --- стриминг ---
    def stream(self, p, budget=.004, sync=False):
        """Прячет далёкие чанки, строит/снимает коллизию вокруг игрока. Вызывать каждый кадр."""
        n = len(self.chunks)
        for _ in range(n if sync else min(n, 40)):
            c = self.chunks[self._i]
            self._i = (self._i + 1) % n
            show = c.dist(p) < VIEW
            if show != c.shown:
                c.node.enabled, c.shown = show, show
        np_ = len(self.props)
        for _ in range(np_ if sync else min(np_, 24)):
            pr = self.props[self._pi]
            self._pi = (self._pi + 1) % np_
            dx, dy, dz = pr.pos[0] - p[0], pr.pos[1] - p[1], pr.pos[2] - p[2]
            near = dx * dx + dy * dy + dz * dz < PROP_R * PROP_R
            if near != pr.shown:
                self._prop_show(pr, near)
        cell = (int(floor(p[0] / CELL)), int(floor(p[1] / CELL)), int(floor(p[2] / CELL)))
        if cell != self._cell:
            self._cell = cell
            r = int(COL_R / CELL) + 1
            cx, cy, cz = (cell[0] + .5) * CELL, (cell[1] + .5) * CELL, (cell[2] + .5) * CELL
            want = []
            for i in range(cell[0] - r, cell[0] + r + 1):
                for j in range(cell[1] - r, cell[1] + r + 1):
                    for k in range(cell[2] - r, cell[2] + r + 1):
                        key = (i, j, k)
                        if (key in self.col or key in self.col_np or key in self.col_gr) and key not in self.col_nodes:
                            d = ((i + .5) * CELL - p[0]) ** 2 + ((j + .5) * CELL - p[1]) ** 2 + ((k + .5) * CELL - p[2]) ** 2
                            if d <= (COL_R + CELL) ** 2:
                                want.append((d, key))
            self._pending = [k for _, k in sorted(want, reverse=True)]       # ближние - с конца
            for key in [k for k in self.col_nodes
                        if ((k[0] + .5) * CELL - p[0]) ** 2 + ((k[1] + .5) * CELL - p[1]) ** 2
                        + ((k[2] + .5) * CELL - p[2]) ** 2 > (COL_KEEP + CELL) ** 2]:
                self.col_nodes.pop(key).removeNode()
        t0 = _t.perf_counter()
        while self._pending:
            self._build_cell(self._pending.pop())
            if not sync and _t.perf_counter() - t0 > budget:
                break

    def _build_cell(self, key):
        if key in self.col_nodes or not (key in self.col or key in self.col_np or key in self.col_gr):
            return
        grp = self.colroot.attachNewNode('c')
        if key in self.col:
            _col_node(grp, self.col[key], 'c')
        if key in self.col_np:
            _col_node(grp, self.col_np[key], 'np')
        if key in self.col_gr:
            _col_node(grp, self.col_gr[key], 'gr')
        self.col_nodes[key] = grp
        if self._colvis:
            for n in grp.findAllMatches('**/+CollisionNode'):
                n.show()

    def ensure_around(self, p, r):
        """Достроить коллизию в кубе радиусом r вокруг точки (для выстрелов портала и т.п.)."""
        for i in range(int(floor((p[0] - r) / CELL)), int(floor((p[0] + r) / CELL)) + 1):
            for j in range(int(floor((p[1] - r) / CELL)), int(floor((p[1] + r) / CELL)) + 1):
                for k in range(int(floor((p[2] - r) / CELL)), int(floor((p[2] + r) / CELL)) + 1):
                    self._build_cell((i, j, k))

    def ensure_segment(self, o, d, t0, t1):
        """Достроить коллизию в ячейках вдоль отрезка o + d*t, t in [t0, t1] (дальний луч)."""
        t, step, seen = t0, CELL * .5, set()
        while True:
            key = (int(floor((o[0] + d[0] * t) / CELL)), int(floor((o[1] + d[1] * t) / CELL)),
                   int(floor((o[2] + d[2] * t) / CELL)))
            if key not in seen:
                seen.add(key)
                self._build_cell(key)
            if t >= t1:
                break
            t = min(t1, t + step)

    # --- пропсы ---
    def setup_props(self, root, manifest):
        self._root = Path(root)
        for e in self.entities:
            info = manifest.get((e.get('model') or '').lower())
            if info and 'pos' in e:
                p = Prop(e, info)
                self.props.append(p)
                if e.get('targetname'):
                    self.props_by_name.setdefault(e['targetname'], []).append(p)
                an = info.get('anims', [])
                if 'open' in an and 'close' in an and not info.get('static'):
                    self.pdoors.append(p)             # двери лифта и т.п.: открываются при приближении

    def _prop_show(self, p, on):
        if p.failed:
            return
        if on and p.holder is None:
            try:
                from direct.actor.Actor import Actor
                model = _load_glb(self._root / p.info['file'])
                rot = p.src.get('rot', (0, 0, 0))
                fix = next((v for k, v in PROP_YAW_FIX.items() if k in (p.src.get('model') or '').lower()), 0.0)
                holder = Entity(parent=self, position=p.pos, rotation=(rot[0], rot[1] + fix, rot[2]))
                if p.info.get('anims') and not p.info.get('static'):
                    p.actor = Actor(model)
                    p.actor.reparentTo(holder)
                    names = p.actor.getAnimNames()
                    want = (p.src.get('kv', {}).get('defaultanim') or '').lower()
                    pick = next((n for n in names if n.lower() == want), None) or \
                        next((n for n in names if n.lower() == 'idle'), None) or \
                        next((n for n in names if n.lower().startswith('idle')), None)
                    p.model = model
                    if pick:
                        p.fix_pose(pick)                     # поза анимации = bind-поза (двери не «поперёк»)
                        p.actor.loop(pick)
                else:
                    model.copyTo(holder)
                p.holder = holder
            except Exception as ex:
                p.failed = True
                print('проп не загрузился:', p.info.get('file'), ex)
                return
        if p.holder is not None and on != p.shown:
            p.holder.enabled = on
        p.shown = on

    # --- двери ---
    def tick(self, p, dt):
        for pr in self.pdoors:                       # двери-пропсы с клипами open/close
            if pr.actor is None or not pr.shown:
                continue
            d2 = (pr.pos[0] - p[0]) ** 2 + (pr.pos[1] - p[1]) ** 2 + (pr.pos[2] - p[2]) ** 2
            if not pr.opened and d2 < 4.5 ** 2:
                pr.play('open')
                pr.opened = True
            elif pr.opened and d2 > 7.0 ** 2:
                pr.play('close')
                pr.opened = False
        for d in self.doors:
            near = (Vec3(p[0], p[1], p[2]) - d['center']).length() < d['reach']
            d['t'] = min(1.0, d['t'] + dt * d['speed'] / d['dist']) if near else max(0.0, d['t'] - dt * d['speed'] / d['dist'])
            d['holder'].position = d['base'] + d['dir'] * (d['dist'] * d['t'])

    # --- отладка: показать коллизию (полупрозрачные полигоны) ---
    def show_collision(self, on=True):
        self._colvis = on
        for n in self.findAllMatches('**/+CollisionNode'):
            (n.show if on else n.hide)()

    # --- отладка: метки сущностей ---
    def show_markers(self, on=True):
        if self._markers is None and on:
            self._markers = Entity(parent=self)
            for e in self.entities:
                if 'pos' in e and e['classname'].startswith(MARKER_CLASSES):
                    h = abs(hash(e['classname']))
                    Entity(parent=self._markers, model='cube', position=e['pos'], scale=.35,
                           color=color.rgba32(60 + h % 180, 60 + (h >> 8) % 180, 60 + (h >> 16) % 180, 255))
        if self._markers is not None:
            self._markers.enabled = on
        return self._markers


def _door_info(src):
    kv = src.get('kv', {})
    try:
        pit, yaw = (float(x) for x in (kv.get('movedir', '0 0 0').split() + ['0', '0'])[:2])
    except ValueError:
        return None
    s = (cos(radians(pit)) * cos(radians(yaw)), cos(radians(pit)) * sin(radians(yaw)), -sin(radians(pit)))
    direction = Vec3(s[0], s[2], s[1])                         # Source (x,y,z) -> Ursina (x,z,y)
    b = src.get('bounds') or [[0, 0, 0], [1, 1, 1]]
    size = [abs(b[1][i] - b[0][i]) for i in range(3)]
    dist = sum(abs(direction[i]) * size[i] for i in range(3)) - float(kv.get('lip', 0)) * UNIT
    base = _brush_base(src)
    center = Vec3(*[base[i] + (b[0][i] + b[1][i]) / 2 for i in range(3)])
    return direction, max(dist, .1), max(float(kv.get('speed', 100)) * UNIT, .2), center


def load_portal_map(name, root=None, lightmaps=True, brushes=True, props=True):
    global _SHADER, _WHITE
    from PIL import Image
    root = _data_root(root)
    d = root / 'maps' / name
    meta = json.loads((d / 'map.json').read_text())
    if _SHADER is None:
        _SHADER = Shader(language=Shader.GLSL, vertex=_VERT, fragment=_FRAG)
        _WHITE = Texture(Image.new('RGB', (1, 1), (128, 128, 128)))
    lm_tex = Texture(d / meta['lightmap']) if lightmaps and meta.get('lightmap') else None
    world = World()
    groups, coll, coll_np, coll_gr = _world_data(d, meta)
    world.col, world.col_np, world.col_gr = coll, coll_np, coll_gr
    cells = {}
    for (cell, tex, alpha, use_lm), g in groups:
        node = cells.get(cell)
        if node is None:
            node = cells[cell] = [Entity(parent=world), [1e9] * 3, [-1e9] * 3]
        _entity(node[0], root, g, tex, alpha, use_lm, lm_tex)
        for ax in range(3):
            s = g[0][ax::3]
            node[1][ax], node[2][ax] = min(node[1][ax], min(s)), max(node[2][ax], max(s))
    world.chunks = [Chunk(n, lo, hi) for n, lo, hi in cells.values()]

    world.entities = meta.get('entities', [])
    for e in world.entities:
        world.by_class.setdefault(e['classname'], []).append(e)
        if e['classname'] == 'func_noportal_volume' and e.get('bounds'):
            world.noportal_volumes.append(tuple(tuple(v) for v in e['bounds']))
    if brushes:
        srcs = {e['brush']: e for e in world.entities if 'brush' in e}
        clip = meta.get('clip', {})
        ids = sorted({int(k) for k in meta.get('brushes', {})} | {int(k) for k in clip if k != '0'})
        for mi in ids:
            b, src = meta.get('brushes', {}).get(str(mi), {'parts': []}), srcs.get(mi)
            cls = src['classname'] if src else ''
            holder = Entity(parent=world, position=_brush_base(src))
            holder.src = src
            bg, bc, bgr = {}, {}, {}
            for p in b['parts']:
                p = dict(p, _path=d / (p['model'] + '.obj'), alpha=p.get('alpha'))
                _add_part(p, cls in SOLID_BRUSH and _is_solid(p), bg, bc, coll_gr=bgr)
            if cls in SOLID_BRUSH and str(mi) in clip:
                _add_clip(clip[str(mi)], bc)                              # коллизия брашей без видимых граней
            for (_, tex, alpha, use_lm), g in bg.items():
                _entity(holder, root, g, tex, alpha, use_lm, lm_tex)
            for ck, arr in bc.items():
                _col_node(holder, arr, f'np_b{mi}_{ck}')              # брашевые сущности: порталы нельзя
            for ck, arr in bgr.items():
                _col_node(holder, arr, f'gr_b{mi}_{ck}')              # решётки на брашах: порталом можно стрелять сквозь
            world.brush_entities[mi] = holder
            if cls.startswith('func_door') and 'rotating' not in cls and src:
                info = _door_info(src)
                if info:
                    world.doors.append({'holder': holder, 'dir': info[0], 'dist': info[1], 'speed': info[2],
                                        'center': info[3], 'reach': 3.5 + info[1] / 2, 't': 0.0,
                                        'base': Vec3(*holder.position)})
    if props and (root / 'models.json').exists():
        try:
            import gltf  # noqa: F401
            world.setup_props(root, json.loads((root / 'models.json').read_text()))
        except ImportError:
            print('пропсы выключены: нет модуля gltf (pip install panda3d-gltf)')
    spawn = tuple(meta['spawn'])
    world.stream(spawn, sync=True)               # коллизия вокруг старта готова сразу
    return world, spawn
