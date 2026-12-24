"""FrameColor R2 detached CPU tool-model contract; not a Nodewerk runtime."""
import argparse
import ast
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import struct
from types import ModuleType


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def pinned(path, digest):
    data = path.read_bytes()
    need(sha256(data).hexdigest() == digest, f"wrong source bytes: {path.name}")
    return data


def source_functions(name, raw, names, **namespace):
    """Reuse exact pinned pure functions; skip unrelated CLI/compiler imports."""
    tree = ast.parse(raw)
    tree.body = [n for n in tree.body if getattr(n, "name", None) in names or
                 any(isinstance(t, ast.Name) and t.id in names for t in getattr(n, "targets", ()))]
    import sys
    module = ModuleType(name)
    sys.modules[name] = module
    module.__dict__.update(namespace)
    exec(compile(tree, name, 'exec'), module.__dict__)
    return module


def load_sources(root):
    raw = pinned(root / 'theta_final.k', 'abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48')
    paths = [
        ('gen5_source_inputs.py','0a10a8721ddc1495ea6e7299bc17fad33e0f0705dad12faef259a963bc4a0666'),
        ('nwp_frame_color_resolve.py','336ae27a852d64e4011f4753d6ab79bb12dea7c725e5c2e7c48f475dd4247ed4'),
    ]
    gen5, kernel = (pinned(root / name, digest) for name, digest in paths)
    ops = source_functions('stock_gen5_subset',gen5,
                           {'OPERATORS','require','string','Owner','read_owners','verify_routes'},
                           dataclass=dataclass,struct=struct)
    resolve = source_functions('stock_resolve_subset',kernel,
                               {'_check','ResolveError','_pow2_extent','_axis','_round_even','resolve_rgba8'})
    o = ops.read_owners(raw)
    ops.verify_routes(raw, o)
    # Serialize actual .k graph route. Reduction edges are explicit four-pool
    # model edges; the .k nesting is not a cascade edge.
    mats = {o[m].name: m for m in (731,732)}
    ids = {o[i].name: i for i in o}
    target_rows = [(i, ids[o[i].links[0]]) for i in (983,987)]
    dimensions = lambda owner: [1 << x for x in o[owner].words[:2]]
    plan = {
        'backend': 'four-pool-tool-model', 'event': 50, 'gate': 991,
        'visible_viewport': 723,
        'producer': {'viewport': 979,'color': 982,'extent': [512,256],
                     'color_words': list(o[982].words)},
        'reductions': [{'copy': i,'target': t,'extent': dimensions(t),
                        'from': [979,982]} for i,t in target_rows],
        'materials': [{'owner':m,'tex0':ids[o[m].links[0]],'tex1':ids[o[m].links[1]]}
                      for m in (731,732)],
        'draw': {'matlink':717,'material':mats[o[717].links[0]],
                 'mask':o[717].words[0],'added_mesh_pass':o[717].words[1],
                 'scope':'all-drawable-faces'},
    }
    # Close the Gen10 source declaration independently of the Event50 route.
    def record(offset, opcode):
        words = struct.unpack_from('<13I',raw,offset)
        need(words[0] == opcode, 'Gen10 record type')
        name, pos = ops.string(raw,offset+52)
        links = []
        for _ in range((words[6] >> 12) & 15):
            token,pos = ops.string(raw,pos)
            links.append(token)
        return name, links, struct.unpack_from(f'<{words[6]&255}I',raw,pos)

    need(struct.unpack_from('<3I',raw,238476)==(1175,352<<16,416<<16),
         'Gen10 event 0')
    viewport = record(139820,0xf0)[2]
    need(viewport[:3] == (0,3,0xff000000),'Gen10 viewport clear')
    need(record(140392,0xeb)[1] == ['rt.g10roehre'] and
         record(140520,0x26) == ('rt.g10roehre',[],(9,9,1)),'Gen10 target')
    roles = []
    for owner, mat_at, link_at in [(1164,140824,136308),(1165,141192,136392)]:
        name,links,words = record(mat_at,0xd0)
        _,selected,mask_and_pass = record(link_at,0x96)
        need(links == ['rt.g10roehre']+['']*6 and selected == [name] and mask_and_pass == (0,0),
             'Gen10 material binding')
        roles.append({'owner':owner,'argb':words[28]})
    need([r['argb'] for r in roles] == [0xffffffff,0xffc8c8c8],'Gen10 modulation')
    temporal = {'target':1160,'extent':[512,512],
                'viewport':1155,'clear_flags':viewport[1],
                'previous_reader':roles[0],'committed_reader':roles[1]}
    return plan, temporal, resolve.resolve_rgba8


def canon(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(',',':'), allow_nan=False)


@dataclass(frozen=True,eq=False)
class Epoch:
    rgba: bytes
    number: int


@dataclass(frozen=True,eq=False)
class View:
    number: int
    rgba: bytes


class Event50:
    def __init__(self, source, route, derived, kernel):
        need(canon(route) == canon(derived), 'not the pinned Event50 graph/model')
        need(isinstance(source, Epoch) and type(source.rgba) is bytes and
             len(source.rgba) == 512*256*4 and type(source.number) is int and source.number >= 0,
             'not a completed 512x256 packed producer')
        self.source = source
        self.kernel = kernel
        self.pending = {r['copy']:tuple(r['extent']) for r in derived['reductions']}
        self.issued = {}
        draw = derived['draw']
        self.material = draw['material']
        target = next(r for r in derived['materials'] if r['owner']==self.material)
        self.tex0 = next(r['copy'] for r in derived['reductions'] if r['target']==target['tex0'])
        self.tex1 = target['tex1']

    def reduce(self, node, source):
        need(source is self.source, 'not this held producer epoch; cascade or stale')
        need(node in self.pending, 'unexpected or repeated sibling')
        w,h = self.pending[node]
        out = View(node,self.kernel(source.rgba,512,256,w,h))
        self.issued[node] = out
        del self.pending[node]
        return out

    def draw(self, by_node):
        need(not self.pending and set(by_node)==set(self.issued),'incomplete views')
        need(all(by_node[n] is v for n,v in self.issued.items()),'stale or foreign view')
        return self.material,by_node[self.tex0],self.tex1


@dataclass(frozen=True,eq=False)
class Generation:
    witness: bytes


class TemporalTrial:
    """One explicit synthetic transition; no invented prior content or cadence."""
    def __init__(self):
        self.prev=self.pending=self.committed=None

    def open(self, seed, *, backend, target, reason):
        self.prev=self.pending=self.committed=None
        need(backend=='four-pool-tool-model' and target==1160, 'not Gen10 pool-model target')
        need(reason=='synthetic-explicit-seed' and isinstance(seed,Generation),'unknown prior')
        self.prev=seed

    def begin(self, seed, *, continuity, sample):
        need(continuity=='one-explicit-step' and seed is not None and seed is self.prev and
             self.pending is None and self.committed is None,'unbound predecessor or cadence')
        self.pending=Generation(sample(seed.witness))
        return self.pending

    def retire(self, write, *, retired):
        need(write is not None and write is self.pending and retired is True,'not this retired write')
        self.committed = write
        self.pending = None

    def direct(self, now):
        need(now is not None and now is self.committed,'not committed current')
        return now.witness


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('pinned_inputs',type=Path)
    p.add_argument('--extract-routes', action='store_true', required=True)
    arg = p.parse_args()
    event, history, _ = load_sources(arg.pinned_inputs)
    print(json.dumps({'event50':event,'gen10':history},sort_keys=True,indent=2))
