"""mdl2glb: модель Source (MDL v44-49 + VVD + VTX) -> GLB с костями, скинингом и анимациями.
Без внешних зависимостей. Координаты: Source (x,y,z, Z-up) -> glTF (-y, z, -x) * scale, так что после
загрузки через panda3d-gltf в Ursina нос модели (+x Source) смотрит в +Z, и Entity.rotation = (pitch, 90-yaw, roll)
из map.json ставит её правильно (см. portal2ursina.sh).

    glb, info = convert_model(read, 'models/props/round_elevator_body', scale=0.03, resolve=..., get_texture=..., tex_dir=...)
      read(rel)        -> bytes | None   (файл ресурса по относительному пути)
      resolve(dirs, n) -> путь материала без 'materials/' и '.vmt' | None
      get_texture(mat) -> {'file': имя в tex_dir | None, 'alpha': None|'test'|'blend'|'glass'}
"""
import json
import math
import struct
from pathlib import Path


def _u(fmt, d, o=0):
    return struct.unpack_from('<' + fmt, d, o)


def _cstr(d, o):
    return d[o:d.index(b'\0', o)].decode('latin1')


# ───────────────────────── MDL ─────────────────────────
def parse_mdl(d):
    if d[:4] != b'IDST':
        raise ValueError('не MDL')
    ver = _u('i', d, 4)[0]
    if not 44 <= ver <= 49:
        raise ValueError(f'версия MDL {ver} не поддерживается')
    nb, bo = _u('2i', d, 156)
    nan, ano = _u('2i', d, 180)
    nseq, seqo = _u('2i', d, 188)
    ntex, texo = _u('2i', d, 204)
    ncd, cdo = _u('2i', d, 212)
    nref, nfam, famo = _u('3i', d, 220)
    nbp, bpo = _u('2i', d, 232)
    ninc, inco = _u('2i', d, 336) if len(d) > 344 else (0, 0)

    bones = []
    for i in range(nb):
        o = bo + i * 216
        name_off, parent = _u('2i', d, o)
        bones.append(dict(name=_cstr(d, o + name_off), parent=parent, pos=_u('3f', d, o + 32),
                          quat=_u('4f', d, o + 44), rot=_u('3f', d, o + 60),
                          pscale=_u('3f', d, o + 72), rscale=_u('3f', d, o + 84)))
    textures = [_cstr(d, texo + i * 64 + _u('i', d, texo + i * 64)[0]) for i in range(ntex)]
    cdtex = [_cstr(d, _u('i', d, cdo + 4 * i)[0]) for i in range(ncd)]
    skin = list(_u(f'{nref}h', d, famo)) if nref and nfam else []

    parts = []
    for i in range(nbp):
        o = bpo + i * 16
        nm, _base, mo = _u('3i', d, o + 4)
        models = []
        for j in range(nm):
            m = o + mo + j * 148
            nmesh, meshidx, nvert, vindex = _u('4i', d, m + 72)
            meshes = []
            for k in range(nmesh):
                mm = m + meshidx + k * 116
                mat, _mi, nv, voff = _u('4i', d, mm)
                meshes.append(dict(material=mat, numverts=nv, vertexoffset=voff))
            models.append(dict(vindex=vindex, nvert=nvert, meshes=meshes))
        parts.append(models)

    descs = []
    for i in range(nan):
        o = ano + i * 100
        base, name_off, fps, flags, frames = _u('iifii', d, o)
        animblock, animindex = _u('2i', d, o + 52)
        sect_off, sect_frames = _u('2i', d, o + 80)
        descs.append(dict(o=o, name=_cstr(d, o + name_off), fps=fps, flags=flags, frames=frames,
                          block=animblock, index=animindex, sect_off=sect_off, sect_frames=sect_frames))
    seqs = []
    for i in range(nseq):
        o = seqo + i * 212
        name_off = _u('i', d, o + 4)[0]
        flags = _u('i', d, o + 12)[0]
        nblend, aio = _u('2i', d, o + 56)
        gs = _u('2i', d, o + 68)
        first = _u('h', d, o + aio)[0] if nblend > 0 else -1
        seqs.append(dict(name=_cstr(d, o + name_off), flags=flags, anim=first, blends=nblend, group=gs))
    return dict(version=ver, bones=bones, textures=textures, cdtex=cdtex, skin=skin, parts=parts,
                descs=descs, seqs=seqs, includes=ninc)


# ───────────────────────── анимации ─────────────────────────
def _quat48(d, o):
    x, y, z = _u('3H', d, o)
    qx, qy, qz = (x - 32768) / 32768.0, (y - 32768) / 32768.0, ((z & 0x7FFF) - 16384) / 16384.0
    w = math.sqrt(max(0.0, 1 - qx * qx - qy * qy - qz * qz))
    return (qx, qy, qz, -w if z >> 15 else w)


def _quat64(d, o):
    b0, b1 = _u('2I', d, o)
    xs, ys, zs = b0 & 0x1FFFFF, (((b1 & 0x3FF) << 11) | (b0 >> 21)), (b1 >> 10) & 0x1FFFFF
    x, y, z = ((v - 1048576) * (1 / 1048576.5) for v in (xs, ys, zs))
    w = math.sqrt(max(0.0, 1 - x * x - y * y - z * z))
    return (x, y, z, -w if b1 & 0x80000000 else w)


def _euler_quat(a):
    sr, cr = math.sin(a[0] * .5), math.cos(a[0] * .5)
    sp, cp = math.sin(a[1] * .5), math.cos(a[1] * .5)
    sy, cy = math.sin(a[2] * .5), math.cos(a[2] * .5)
    return (sr * cp * cy - cr * sp * sy, cr * sp * cy + sr * cp * sy,
            cr * cp * sy - sr * sp * cy, cr * cp * cy + sr * sp * sy)


def _rle(d, o, count):
    vals = [0] * count
    n = 0
    valid, total = d[o], d[o + 1]
    o += 2
    while n < count:
        if valid:
            seg = _u(f'{valid}h', d, o)
            o += 2 * valid
            take = min(valid, count - n)
            vals[n:n + take] = seg[:take]
            n += take
        rep = total - valid
        if rep > 0 and n < count:
            last = vals[n - 1] if n else 0
            take = min(rep, count - n)
            vals[n:n + take] = [last] * take
            n += take
        if n >= count:
            break
        valid, total = d[o], d[o + 1]
        o += 2
        if valid == 0 and total == 0:
            break
    return vals


def _read_frames(d, o, bones, nframes):
    """Блок анимации с офсета o -> {bone: ([pos...], [quat...])}  (по кадрам, в системе Source)."""
    res = {}
    for _ in range(len(bones)):
        bi, flags = d[o], d[o + 1]
        if bi == 255:
            break
        nxt = _u('h', d, o + 2)[0]
        b = bones[bi]
        p = o + 4
        delta = bool(flags & 0x10)
        if flags & 0x02:
            q = [_quat48(d, p)] * nframes
            p += 6
        elif flags & 0x20:
            q = [_quat64(d, p)] * nframes
            p += 8
        elif flags & 0x08:
            offs = _u('3h', d, p)
            ang = [[0.0] * nframes for _ in range(3)]
            for ax in range(3):
                if offs[ax] > 0:
                    ang[ax] = [v * b['rscale'][ax] for v in _rle(d, p + offs[ax], nframes)]
            base = (0, 0, 0) if delta else b['rot']
            q = [_euler_quat((ang[0][f] + base[0], ang[1][f] + base[1], ang[2][f] + base[2])) for f in range(nframes)]
            p += 6
        else:
            q = [(0, 0, 0, 1) if delta else b['quat']] * nframes
        if flags & 0x01:
            pos = [tuple(_u('3e', d, p))] * nframes
            p += 6
        elif flags & 0x04:
            offs = _u('3h', d, p)
            v3 = [[0.0] * nframes for _ in range(3)]
            for ax in range(3):
                if offs[ax] > 0:
                    v3[ax] = [v * b['pscale'][ax] for v in _rle(d, p + offs[ax], nframes)]
            base = (0, 0, 0) if delta else b['pos']
            pos = [(v3[0][f] + base[0], v3[1][f] + base[1], v3[2][f] + base[2]) for f in range(nframes)]
        else:
            pos = [(0, 0, 0) if delta else b['pos']] * nframes
        res[bi] = (pos, q)
        if nxt <= 0:
            break
        o += nxt
    return res


def read_anim(d, desc, bones):
    n = desc['frames']
    if desc['block'] != 0:
        raise ValueError('анимация во внешнем .ani')
    if desc['flags'] & 0x40:
        raise ValueError('frame-анимация (FRAMEANIM) не поддержана')
    if desc['sect_off'] and desc['sect_frames'] > 0:
        per = desc['sect_frames']
        nsec = n // per + 2
        secs = [_u('2I', d, desc['o'] + desc['sect_off'] + 8 * i) for i in range(nsec)]
        out, done = {}, 0
        for si, (blk, aoff) in enumerate(secs):
            cnt = per if si < nsec - 2 else n - (nsec - 2) * per
            if done >= n or cnt <= 0:
                break
            if blk != 0:
                raise ValueError('секция во внешнем .ani')
            adj = aoff + (desc['index'] - secs[0][1])
            part = _read_frames(d, desc['o'] + adj, bones, cnt)
            for bi, (pp, qq) in part.items():
                cur = out.setdefault(bi, ([bones[bi]['pos']] * n, [bones[bi]['quat']] * n))
                cur[0][done:done + cnt] = pp
                cur[1][done:done + cnt] = qq
            done += cnt
        return out
    return _read_frames(d, desc['o'] + desc['index'], bones, n)


# ───────────────────────── VVD / VTX ─────────────────────────
def parse_vvd(d):
    if d[:4] != b'IDSV':
        raise ValueError('не VVD')
    lods = _u('8i', d, 16)
    nfix, fixo, vo, _to = _u('4i', d, 48)
    n = lods[0]
    end = _to if _to > vo else len(d)
    raw = [d[vo + i * 48: vo + i * 48 + 48] for i in range((end - vo) // 48)]
    if nfix:
        verts = []
        for i in range(nfix):
            lod, src, cnt = _u('3i', d, fixo + 12 * i)
            if lod >= 0:
                verts.extend(raw[src:src + cnt])
    else:
        verts = raw[:n]
    out = []
    for r in verts:
        w = _u('3f', r, 0)
        b = _u('3B', r, 12)
        nb = r[15]
        out.append((w, b, nb, _u('3f', r, 16), _u('3f', r, 28), _u('2f', r, 40)))
    return out


def _vtx_try(d, extra):
    sgs, sts = (33, 35) if extra else (25, 27)
    nbp, bpo = _u('2i', d, 28)
    res = []
    for bp in range(nbp):
        bo = bpo + bp * 8
        nm, mo = _u('2i', d, bo)
        models = []
        for m in range(nm):
            mdo = bo + mo + m * 8
            nl, lo = _u('2i', d, mdo)
            if nl < 1:
                models.append([])
                continue
            lodo = mdo + lo                       # LOD 0
            nmesh, meo, _sw = _u('2if', d, lodo)
            meshes = []
            for k in range(nmesh):
                meh = lodo + meo + k * 9
                nsg, sgo = _u('2i', d, meh)
                tris = []
                for g in range(nsg):
                    go = meh + sgo + g * sgs
                    nv, vo, ni, io, ns, so = _u('6i', d, go)
                    if ni % 3 or go + vo + nv * 9 > len(d) or go + io + ni * 2 > len(d) or go + so > len(d):
                        raise ValueError('vtx layout')
                    orig = [_u('H', d, go + vo + i * 9 + 4)[0] for i in range(nv)]
                    idx = _u(f'{ni}H', d, go + io) if ni else ()
                    if idx and max(idx) >= nv:
                        raise ValueError('vtx layout')
                    strips = []
                    for s in range(ns):
                        st = go + so + s * sts
                        sni, sio, _snv, _svo, _sb, sflags = _u('4iHB', d, st)
                        strips.append((sni, sio, sflags))
                    for sni, sio, sflags in strips or [(ni, 0, 1)]:
                        sl = idx[sio:sio + sni]
                        if sflags & 2 and not sflags & 1:                       # tri-strip
                            for t in range(len(sl) - 2):
                                a, b_, c = (sl[t], sl[t + 1], sl[t + 2]) if t % 2 == 0 else (sl[t + 1], sl[t], sl[t + 2])
                                tris.append((orig[a], orig[b_], orig[c]))
                        else:
                            for t in range(0, len(sl) - 2, 3):
                                tris.append((orig[sl[t]], orig[sl[t + 1]], orig[sl[t + 2]]))
                meshes.append(tris)
            models.append(meshes)
        res.append(models)
    return res


def parse_vtx(d):
    try:
        return _vtx_try(d, False)
    except (ValueError, struct.error):
        return _vtx_try(d, True)


# ───────────────────────── GLB ─────────────────────────
def _qmul_vec(v):                                   # вектор Source -> glTF (до масштаба)
    return (-v[1], v[2], -v[0])


def _tq(pos, quat, S):
    t = _qmul_vec(pos)
    q = _qmul_vec(quat[:3]) + (quat[3],)
    return (t[0] * S, t[1] * S, t[2] * S), q


def _mat_from_trs(t, q):
    x, y, z, w = q
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    r = ((1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
         (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
         (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)))
    return [[r[0][0], r[0][1], r[0][2], t[0]], [r[1][0], r[1][1], r[1][2], t[1]],
            [r[2][0], r[2][1], r[2][2], t[2]], [0, 0, 0, 1]]


def _mm(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def _inv_rigid(m):
    r = [[m[j][i] for j in range(3)] for i in range(3)]
    t = [-sum(r[i][k] * m[k][3] for k in range(3)) for i in range(3)]
    return [r[0] + [t[0]], r[1] + [t[1]], r[2] + [t[2]], [0, 0, 0, 1]]


class _Glb:
    def __init__(self):
        self.bin = bytearray()
        self.views, self.acc = [], []

    def view(self, data, target=None):
        while len(self.bin) % 4:
            self.bin.append(0)
        v = {'buffer': 0, 'byteOffset': len(self.bin), 'byteLength': len(data)}
        if target:
            v['target'] = target
        self.bin += data
        self.views.append(v)
        return len(self.views) - 1

    def accessor(self, fmt, ctype, atype, values, target=None, minmax=False, normalized=False):
        flat = [x for v in values for x in (v if isinstance(v, (tuple, list)) else (v,))]
        data = struct.pack(f'<{len(flat)}{fmt}', *flat)
        a = {'bufferView': self.view(data, target), 'componentType': ctype, 'count': len(values), 'type': atype}
        if normalized:
            a['normalized'] = True
        if minmax and values:
            n = 1 if atype == 'SCALAR' else len(values[0])
            cols = [[(v if n == 1 else v[i]) for v in values] for i in range(n)]
            a['min'], a['max'] = [min(c) for c in cols], [max(c) for c in cols]
        self.acc.append(a)
        return len(self.acc) - 1


def build_glb(mdl, vvd, vtx, S, materials, animations=True):
    """materials: {индекс_материала_mdl: {'name', 'image': (bytes, mime)|None, 'alpha': ...}}"""
    bones = mdl['bones']
    nb = len(bones)
    G = _Glb()
    nodes, world = [], []
    for i, b in enumerate(bones):
        t, q = _tq(b['pos'], b['quat'], S)
        m = _mat_from_trs(t, q)
        world.append(m if b['parent'] < 0 else _mm(world[b['parent']], m))
        nodes.append({'name': b['name'], 'translation': list(t), 'rotation': list(q)})
    for i, b in enumerate(bones):
        if b['parent'] >= 0:
            nodes[b['parent']].setdefault('children', []).append(i)
    roots = [i for i, b in enumerate(bones) if b['parent'] < 0]

    skinned = bool(animations) and any(ds.get('decoded') and ds['frames'] > 1 for ds in mdl['descs'])   # скин только если есть движение
    prims = []
    images, textures, mats, img_cache = [], [], [], {}
    for bp, models in enumerate(mdl['parts']):
        if not models or not models[0]['meshes']:
            continue
        model = models[0]
        vmodel = vtx[bp][0] if bp < len(vtx) and vtx[bp] else []
        for mi, mesh in enumerate(model['meshes']):
            if mi >= len(vmodel) or not vmodel[mi]:
                continue
            base = model['vindex'] // 48 + mesh['vertexoffset']
            remap, P, N, T, J, W, idx = {}, [], [], [], [], [], []
            for tri in vmodel[mi]:
                for orig in tri:
                    gi = base + orig
                    if gi not in remap:
                        if gi >= len(vvd):
                            raise ValueError(f'индекс вершины {gi} >= {len(vvd)}')
                        wgt, bid, nbn, pos, nor, uv = vvd[gi]
                        remap[gi] = len(P)
                        P.append(tuple(c * S for c in _qmul_vec(pos)))
                        N.append(_qmul_vec(nor))
                        T.append(uv)
                        k = max(1, min(3, nbn))
                        ws = list(wgt[:k]) + [0.0] * (4 - k)
                        bs = list(bid[:k]) + [0] * (4 - k)
                        s = sum(ws) or 1.0
                        if sum(wgt[:k]) <= 0:
                            ws, bs = [1.0, 0, 0, 0], [bid[0], 0, 0, 0]
                            s = 1.0
                        J.append(tuple(min(b_, nb - 1) for b_ in bs))
                        W.append(tuple(w / s for w in ws))
                    idx.append(remap[gi])
            if not idx:
                continue
            attrs = {'POSITION': G.accessor('f', 5126, 'VEC3', P, 34962, True),
                     'NORMAL': G.accessor('f', 5126, 'VEC3', N, 34962),
                     'TEXCOORD_0': G.accessor('f', 5126, 'VEC2', T, 34962)}
            if skinned:
                attrs['JOINTS_0'] = G.accessor('B', 5121, 'VEC4', J, 34962)
                attrs['WEIGHTS_0'] = G.accessor('f', 5126, 'VEC4', W, 34962)
            # обмотка: Source (по часовой для лица) -> glTF (против); порядок меняем один раз
            ind = [x for t in range(0, len(idx), 3) for x in (idx[t], idx[t + 2], idx[t + 1])]
            prim = {'attributes': attrs, 'indices': G.accessor('I', 5125, 'SCALAR', ind, 34963), 'mode': 4}
            mat = materials.get(mesh['material'])
            if mat is not None:
                key = mat['name']
                if key not in img_cache:
                    m = {'name': key, 'doubleSided': True, 'pbrMetallicRoughness': {'metallicFactor': 0.0, 'roughnessFactor': 1.0}}
                    if mat.get('image'):
                        data, mime = mat['image']
                        images.append({'bufferView': G.view(data), 'mimeType': mime})
                        textures.append({'source': len(images) - 1})
                        m['pbrMetallicRoughness']['baseColorTexture'] = {'index': len(textures) - 1}
                    if mat.get('alpha') == 'test':
                        m['alphaMode'], m['alphaCutoff'] = 'MASK', 0.5
                    elif mat.get('alpha') in ('blend', 'glass'):
                        m['alphaMode'] = 'BLEND'
                    mats.append(m)
                    img_cache[key] = len(mats) - 1
                prim['material'] = img_cache[key]
            prims.append(prim)
    if not prims:
        raise ValueError('нет геометрии')

    mesh_node = {'name': 'mesh', 'mesh': 0}
    gltf = {'asset': {'version': '2.0', 'generator': 'portal2ursina mdl2glb'}, 'scene': 0,
            'meshes': [{'name': 'mesh', 'primitives': prims}]}
    if skinned:
        ibm = [tuple(x for col in range(4) for x in (m[0][col], m[1][col], m[2][col], m[3][col]))
               for m in (_inv_rigid(w) for w in world)]
        mesh_node['skin'] = 0
        gltf['skins'] = [{'joints': list(range(nb)), 'skeleton': roots[0] if roots else 0,
                          'inverseBindMatrices': G.accessor('f', 5126, 'MAT4', ibm)}]
    all_nodes = nodes + [mesh_node]
    gltf['scenes'] = [{'nodes': roots + [len(nodes)]}]
    anim_names = []
    if skinned and animations:
        anims = []
        seen = set()
        for sq in mdl['seqs']:
            if sq['anim'] < 0 or sq['anim'] >= len(mdl['descs']):
                continue
            ds = mdl['descs'][sq['anim']]
            if ds['flags'] & 0x04 or sq['flags'] & 0x0200 or ds['frames'] < 1:     # delta/additive
                continue
            name = sq['name']
            if name in seen:
                continue
            frames = ds['decoded']
            if not frames:
                continue
            seen.add(name)
            n = ds['frames']
            fps = ds['fps'] or 30.0
            times = [i / fps for i in range(n)]
            samplers, channels = [], []
            tin = G.accessor('f', 5126, 'SCALAR', times, None, True)
            for bi, (pp, qq) in frames.items():
                tr = [tuple(c * S for c in _qmul_vec(p)) for p in pp]
                rot, prev = [], None
                for q in qq:
                    r = _qmul_vec(q[:3]) + (q[3],)
                    ln = math.sqrt(sum(c * c for c in r)) or 1.0
                    r = tuple(c / ln for c in r)
                    if prev and sum(a * b for a, b in zip(prev, r)) < 0:
                        r = tuple(-c for c in r)
                    rot.append(r)
                    prev = r
                samplers.append({'input': tin, 'output': G.accessor('f', 5126, 'VEC3', tr), 'interpolation': 'LINEAR'})
                channels.append({'sampler': len(samplers) - 1, 'target': {'node': bi, 'path': 'translation'}})
                samplers.append({'input': tin, 'output': G.accessor('f', 5126, 'VEC4', rot), 'interpolation': 'LINEAR'})
                channels.append({'sampler': len(samplers) - 1, 'target': {'node': bi, 'path': 'rotation'}})
            if channels:
                anims.append({'name': name, 'samplers': samplers, 'channels': channels})
                anim_names.append(name)
        if anims:
            gltf['animations'] = anims
    gltf['nodes'] = all_nodes
    gltf['accessors'] = G.acc
    gltf['bufferViews'] = G.views
    gltf['buffers'] = [{'byteLength': len(G.bin)}]
    if images:
        gltf['images'], gltf['textures'] = images, textures
    if mats:
        gltf['materials'] = mats
    js = json.dumps(gltf, separators=(',', ':')).encode()
    js += b' ' * (-len(js) % 4)
    binb = bytes(G.bin) + b'\0' * (-len(G.bin) % 4)
    glb = struct.pack('<4sII', b'glTF', 2, 12 + 8 + len(js) + 8 + len(binb))
    glb += struct.pack('<I4s', len(js), b'JSON') + js + struct.pack('<I4s', len(binb), b'BIN\0') + binb
    return glb, anim_names


def convert_model(read, rel, scale, resolve=None, get_texture=None, tex_dir=None, animations=True):
    """rel без расширения: 'models/props/round_elevator_body'. -> (glb bytes, info dict)."""
    d = read(rel + '.mdl')
    if not d:
        raise FileNotFoundError(rel + '.mdl')
    mdl = parse_mdl(d)
    vvd_b = read(rel + '.vvd')
    if not vvd_b:
        raise FileNotFoundError(rel + '.vvd')
    vvd, vtx, last = parse_vvd(vvd_b), None, None
    for ext in ('.dx90.vtx', '.dx80.vtx', '.sw.vtx'):       # пробуем все варианты VTX
        vtx_b = read(rel + ext)
        if not vtx_b:
            continue
        try:
            vtx = parse_vtx(vtx_b)
            break
        except Exception as e:
            last = e
    if vtx is None:
        raise last or FileNotFoundError(rel + '.dx90.vtx')

    notes = []
    for ds in mdl['descs']:                                  # декодируем только нужные анимации
        ds['decoded'] = None
    used = {sq['anim'] for sq in mdl['seqs'] if 0 <= sq['anim'] < len(mdl['descs'])} if animations else set()
    for i in used:
        ds = mdl['descs'][i]
        try:
            ds['decoded'] = read_anim(d, ds, mdl['bones'])
        except Exception as e:
            notes.append(f"анимация {ds['name']}: {e}")
            ds['decoded'] = None
    if mdl['includes']:
        notes.append(f"подключённых моделей ($includemodel): {mdl['includes']} (их анимации не загружены)")
    for ds in mdl['descs']:
        if ds['decoded'] is None:
            ds['decoded'] = {}
    materials = {}
    if resolve and get_texture:
        refs = {}
        for models in mdl['parts']:
            for model in models[:1]:
                for mesh in model['meshes']:
                    refs[mesh['material']] = None
        for m in refs:
            ti = mdl['skin'][m] if m < len(mdl['skin']) else m
            if ti >= len(mdl['textures']):
                continue
            mat = resolve(mdl['cdtex'], mdl['textures'][ti])
            entry = {'name': mat or mdl['textures'][ti], 'image': None, 'alpha': None}
            if mat:
                t = get_texture(mat)
                entry['alpha'] = t['alpha']
                if t['file'] and tex_dir:
                    p = Path(tex_dir) / t['file']
                    if p.exists():
                        entry['image'] = (p.read_bytes(), 'image/png' if p.suffix == '.png' else 'image/jpeg')
            materials[m] = entry
    glb, anims = build_glb(mdl, vvd, vtx, scale, materials, animations)
    return glb, {'bones': len(mdl['bones']), 'anims': anims, 'notes': notes, 'version': mdl['version']}
