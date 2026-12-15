"""Карты Portal в Ursina: чанки + стриминг коллизии (быстро на телефоне).
    from portal_loader import load_portal_map, list_maps
    world, spawn = load_portal_map('testchmb_a_00')
    ...каждый кадр:  world.stream(player_pos)

Геометрия режется на кубы CHUNK м: камера отсекает невидимые (frustum culling), далёкие прячутся,
а mesh-коллайдеры строятся только рядом с игроком. Разбор OBJ кэшируется в maps/<имя>/chunks.pkl.
"""
import json
import pickle
import time as _t
from pathlib import Path
from ursina import Entity, Texture, Mesh, color

CHUNK = 20.0                 # размер чанка, м
VIEW = 170.0                 # дальше этого чанки скрываются
COL_R = 30.0                 # коллизия строится в этом радиусе
COL_KEEP = COL_R + 20.0      # ...и снимается дальше этого
SKIP = ('refract', 'glasswindow', 'clock_glass')                             # стекло с шейдером — не рисуем
NO_COLLIDE = ('glass', 'lights_', 'signage_', 'clock', 'dev_reflectivity')   # декор без коллизии
CACHE_VER = 2
_tex = {}


def list_maps(root=None):
    root = Path(root) if root else Path(__file__).parent
    return sorted(p.parent.name for p in (root / 'maps').glob('*/map.json'))


def _texture(root, name):
    if name not in _tex:
        _tex[name] = Texture(root / 'textures' / name)
    return _tex[name]


def _parse(path):
    """OBJ -> список треугольников [(v0, v1, v2, uv0, uv1, uv2)]. Обмотка обратная: коллизия Panda односторонняя,
    а грани в этих OBJ смотрят внутрь (рисуем двусторонне, так что на вид это не влияет)."""
    V, T, tris = [], [], []
    for line in Path(path).read_text().splitlines():
        if line.startswith('v '):
            x, y, z = line.split()[1:4]
            V.append((float(x), float(y), float(z)))
        elif line.startswith('vt '):
            u, v = line.split()[1:3]
            T.append((float(u), float(v)))
        elif line.startswith('f '):
            idx = []
            for t in line.split()[1:]:
                p = t.split('/')
                idx.append((V[int(p[0]) - 1], T[int(p[1]) - 1] if len(p) > 1 and p[1] else (0.0, 0.0)))
            for i in range(1, len(idx) - 1):
                a, b, c = idx[0], idx[i + 1], idx[i]                 # обратный порядок
                tris.append((a[0], b[0], c[0], a[1], b[1], c[1]))
    return tris


def _build_cells(d, meta):
    """{(cx,cy,cz): [(texture|None, solid, verts, uvs)]} + bbox каждого чанка."""
    cells = {}
    for p in meta['parts']:
        m, tex = p['model'], p['texture']
        if any(s in m for s in SKIP) or 'refract' in (tex or ''):
            continue
        solid = bool(tex) and not any(s in m for s in NO_COLLIDE)
        buckets = {}
        for t in _parse(d / f'{m}.obj'):
            cx = (t[0][0] + t[1][0] + t[2][0]) / 3
            cy = (t[0][1] + t[1][1] + t[2][1]) / 3
            cz = (t[0][2] + t[1][2] + t[2][2]) / 3
            key = (int(cx // CHUNK), int(cy // CHUNK), int(cz // CHUNK))
            b = buckets.setdefault(key, ([], []))
            b[0].extend(t[:3])
            b[1].extend(t[3:])
        for key, (verts, uvs) in buckets.items():
            cells.setdefault(key, []).append((tex, solid, verts, uvs))
    out = []
    for key, parts in cells.items():
        xs = [v[0] for _, _, vs, _ in parts for v in vs]
        ys = [v[1] for _, _, vs, _ in parts for v in vs]
        zs = [v[2] for _, _, vs, _ in parts for v in vs]
        out.append(((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)), parts))
    return out


def _cells(d, meta):
    cache = d / 'chunks.pkl'
    stamp = (CACHE_VER, CHUNK, (d / 'map.json').stat().st_mtime)
    try:
        with open(cache, 'rb') as fh:
            st, data = pickle.load(fh)
        if st == stamp:
            return data
    except Exception:
        pass
    data = _build_cells(d, meta)
    try:
        with open(cache, 'wb') as fh:
            pickle.dump((stamp, data), fh, protocol=4)
    except Exception:
        pass
    return data


class Chunk:
    __slots__ = ('node', 'lo', 'hi', 'solid', 'col', 'shown')

    def __init__(self, node, lo, hi, solid):
        self.node, self.lo, self.hi, self.solid = node, lo, hi, solid
        self.col, self.shown = False, True

    def dist(self, p):
        dx = max(self.lo[0] - p[0], 0, p[0] - self.hi[0])
        dy = max(self.lo[1] - p[1], 0, p[1] - self.hi[1])
        dz = max(self.lo[2] - p[2], 0, p[2] - self.hi[2])
        return (dx * dx + dy * dy + dz * dz) ** .5

    def set_collider(self, on):
        for e in self.solid:
            e.collider = 'mesh' if on else None
        self.col = on


class World(Entity):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.chunks, self._i = [], 0

    def stream(self, p, budget=.006, sync=False):
        """Вызывать каждый кадр с позицией игрока: прячет далёкие чанки, строит/снимает коллизию."""
        p = (p[0], p[1], p[2])
        n = len(self.chunks)
        if not n:
            return
        # видимость и снятие лишней коллизии: порциями по кругу
        for _ in range(n if sync else min(n, 40)):
            c = self.chunks[self._i]
            self._i = (self._i + 1) % n
            dd = c.dist(p)
            show = dd < VIEW
            if show != c.shown:
                c.node.enabled, c.shown = show, show
            if c.col and dd > COL_KEEP:
                c.set_collider(False)
        # нужная коллизия — ближайшие первыми, в пределах бюджета времени
        need = sorted(((c.dist(p), i) for i, c in enumerate(self.chunks) if c.solid and not c.col),
                      key=lambda x: x[0])
        t0 = _t.perf_counter()
        for dd, i in need:
            if dd > COL_R:
                break
            self.chunks[i].set_collider(True)
            if not sync and _t.perf_counter() - t0 > budget:
                break


def load_portal_map(name, root=None):
    root = Path(root) if root else Path(__file__).parent
    d = root / 'maps' / name
    meta = json.loads((d / 'map.json').read_text())
    world = World()
    for lo, hi, parts in _cells(d, meta):
        node = Entity(parent=world)
        solid = []
        for tex, is_solid, verts, uvs in parts:
            e = Entity(parent=node, model=Mesh(vertices=verts, uvs=uvs, mode='triangle', static=True),
                       texture=_texture(root, tex) if tex else None,
                       color=color.white if tex else color.rgb32(90, 130, 70), double_sided=True)
            if is_solid:
                solid.append(e)
        world.chunks.append(Chunk(node, lo, hi, solid))
    spawn = tuple(meta['spawn'])
    world.stream(spawn, sync=True)               # коллизия вокруг старта готова сразу
    return world, spawn
