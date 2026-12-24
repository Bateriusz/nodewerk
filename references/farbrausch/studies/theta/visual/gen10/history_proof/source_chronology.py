"""Read-only source timeline/lifetime witness; never render, seed or compile a target."""
from hashlib import sha256
from pathlib import Path
import struct, sys, re

def require(test, reason):
    if not test:
        raise ValueError(reason)
raw = Path(sys.argv[1]).read_bytes()
require(sha256(raw).hexdigest() == 'abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48', 'pinned source predicate failed')

def header(o):
    return struct.unpack_from('<13I', raw, o)

def text(o):
    n, = struct.unpack_from('<I', raw, o)
    return (raw[o + 4:o + 4 + n].decode('latin1'), o + 4 + (n + 3 & ~3))

def op(o, kind):
    h = header(o)
    require(h[0] == kind, (o, h[0], kind))
    name, p = text(o + 52)
    links = []
    for _ in range(h[6] >> 12 & 15):
        v, p = text(p)
        links.append(v)
    return (name, links, struct.unpack_from('<%dI' % (h[6] & 255), raw, p))

def edge(a, b):
    x, y, w, p = header(a)[2:6]
    u, v, z, q = header(b)[2:6]
    require(p == q and y + 1 == v and (max(x, u) < min(x + w, u + z)), (a, b))
    return x

def chain(*ids):
    for a, b in zip(ids, ids[1:]):
        edge(a, b)

def order(a, b, c):
    require(edge(a, c) < edge(b, c), (a, b, c))

def event(o, root, a, b):
    require(struct.unpack_from('<3I', raw, o) == (root, a << 16, b << 16), 'pinned source predicate failed')
require(op(140520, 38) == ('rt.g10roehre', [], (9, 9, 1)), 'pinned source predicate failed')
require(op(143664, 38) == ('rt.g10finale', [], (10, 10, 1)), 'pinned source predicate failed')
for o, name in ((140392, 'rt.g10roehre'), (148108, 'rt.g10roehre'), (146740, 'rt.g10finale')):
    require(op(o, 235)[1] == [name], 'pinned source predicate failed')
for o, name, tex, col in ((140824, 'mat.rtg10roehre', 'rt.g10roehre', 4294967295), (141192, 'mat.rtg10roehre2', 'rt.g10roehre', 4291348680), (142772, 'mat.rtg10final', 'rt.g10finale', 4294967295)):
    n, ls, v = op(o, 208)
    require(n == name and ls == [tex] + [''] * 6 and (v[28] == col), 'pinned source predicate failed')
order(140392, 139948, 140464)
chain(148108, 148580)
order(145280, 145860, 146812)
order(146868, 146740, 147108)
require(op(145280, 1)[1] == op(146868, 1)[1] == [op(148580, 2)[0]] == ['scene.g10rtback'], 'pinned source predicate failed')
for name, expected in ((b'rt.g10roehre', [140452, 140576, 140900, 141268, 148168]), (b'rt.g10finale', [142848, 143720, 146800]), (b'mat.rtg10final', [142828, 224936]), (b'scene.g10rttfinale', [148088, 172724, 217184, 217264]), (b'event.bug', [229904, 247776, 247896])):
    require([m.start() for m in re.finditer(re.escape(name), raw)] == expected, name)
for o in (172664, 217124, 217204):
    require(op(o, 1)[1] == ['scene.g10rttfinale'], 'pinned source predicate failed')
require(op(148032, 2)[0] == 'scene.g10rttfinale', 'pinned source predicate failed')
chain(147108, 147484, 148032)
chain(172664, 172744, 172800, 172868)
order(217124, 216080, 218336)
order(217204, 217284, 218392)
require(op(224876, 150)[1] == ['mat.rtg10final'], 'pinned source predicate failed')
chain(224876, 225420, 225936, 226760, 227760, 228424, 229452, 230112, 230472, 230684, 230996, 231324, 232024, 232176, 232232)
require(op(232232, 2)[0] == 'bug.body' and op(223964, 1)[1] == ['bug.body'], 'pinned source predicate failed')
chain(223964, 225144, 225592, 226092, 227048, 227912, 228840, 229848, 230412)
require(op(229848, 6)[0] == 'event.bug' and op(230412, 2)[0] == 'bug' and (op(213164, 1)[1] == ['bug']), 'pinned source predicate failed')
chain(213164, 213396, 214364, 214420, 216080)
chain(214364, 215036, 217284)
for v in ((238476, 1175, 352, 416), (242880, 1176, 416, 448), (243880, 1203, 448, 449), (247612, 1829, 448, 512), (243652, 1830, 512, 592), (247724, 1923, 448, 512), (247844, 1923, 0, 64), (239364, 1474, 0, 16), (243104, 1474, 16, 48)):
    event(*v)
intersects = lambda a, b: max(a[0], b[0]) < min(a[1], b[1])
require(not intersects((0, 48), (448, 449)), 'pinned source predicate failed')
require(not intersects((448, 512), (512, 592)), 'pinned source predicate failed')
require(intersects((448, 449), (448, 512)) and (not intersects((448, 449), (512, 592))), 'pinned source predicate failed')
require(not intersects((0, 64), (448, 592)) and (not intersects((448, 512), (512, 592))), 'pinned source predicate failed')
for b in (352, 416, 448, 449, 512, 592, 609):
    print(b, (b * 480000 + 22) // 23)
print('PASS: source-only chronology and named owner/consumer lifetime; 512 prior/current across 416, 512 then 1024 on [448,449), 1024 retained through active bug [448,512). No target contents inferred.')
