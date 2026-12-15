"""Resolve an authored runnable and all of its declared source identities from a single Git tree."""
from collections import OrderedDict
import json
import os
import re
from pathlib import Path, PurePosixPath
import subprocess
from threading import Lock

ROOT=Path(__file__).resolve().parents[2]
REGISTRY="ci/production-targets.v1.json"
# Ordered delivery roles of a SINGLE editable graph, never standalone targets.
CUBE_EXTENTS={"1080p":(1920,1080),"1440p":(2560,1440),"2160p":(3840,2160)}
CUBE_PROFILE_GUIDE="docs/nw20/native-resolution-profiles.md"
WHOLE_FILM_FIXTURE_DOC="fixtures/whole_film/README.md"
_SNAPSHOT_ENTRIES = 4
_SNAPSHOT_BYTES = 1 << 20
_snapshots = OrderedDict()
_snapshot_lock = Lock()


def _literal_git(root, *args):
    return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=root)


def _snapshot_eligible(root):
    # A replacement-aware caller retains its original uncached Git view.
    # Do not cache this observation or change the process-wide environment.
    if "GIT_REPLACE_REF_BASE" in os.environ:
        return False
    try:
        result = subprocess.run(
            ["git", "--no-replace-objects", "for-each-ref", "--count=1",
             "--format=%(objectname)", "refs/replace/"], cwd=root,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            check=False)
    except OSError:
        return False
    return result.returncode == 0 and result.stdout == b"" and result.stderr == b""


def _snapshot_value(result):
    targets, inputs, cube = result
    return json.dumps([targets, sorted(inputs), cube], separators=(",", ":")).encode("utf-8")


def _snapshot_result(value):
    targets, inputs, cube = json.loads(value)
    return targets, set(inputs), cube

def safe(p):
    if not isinstance(p,str) or not p or any(x in p for x in ("\\",":","\0")) or p!=PurePosixPath(p).as_posix() or p.startswith("/") or ".." in PurePosixPath(p).parts:
        raise ValueError("unsafe production path")
    return p

def resolve(paths, root=ROOT, rev="HEAD"):
    # Only the empty-selection catalog callers share immutable work. Path
    # selection and delegated sample ownership retain their original route.
    if type(paths) is not list or paths or not isinstance(rev, str) or ":" in rev:
        return _resolve(paths, root, rev)
    original_root = root
    root = Path(root).resolve()
    if not _snapshot_eligible(root):
        return _resolve(paths, original_root, rev)
    tree = _literal_git(root, "rev-parse", "--verify", rev + "^{tree}").decode("ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", tree):
        return _resolve(paths, original_root, rev)
    key = json.dumps([str(root), tree], separators=(",", ":")).encode("utf-8")
    if len(key) > _SNAPSHOT_BYTES:
        return _resolve(paths, root, tree, literal=True)
    with _snapshot_lock:
        value = _snapshots.pop(key, None)
        if value is not None:
            _snapshots[key] = value
    if value is not None:
        return _snapshot_result(value)
    # Every contributing read is literal: a replacement added after the
    # eligibility query cannot enter this content-addressed snapshot.
    result = _resolve(paths, root, tree, literal=True)
    value = _snapshot_value(result)
    if len(key) + len(value) <= _SNAPSHOT_BYTES:
        with _snapshot_lock:
            _snapshots.pop(key, None)
            _snapshots[key] = value
            while len(_snapshots) > _SNAPSHOT_ENTRIES:
                _snapshots.popitem(last=False)
    return result


def _resolve(paths, root, rev, *, literal=False):
    def git(*args):
        return subprocess.check_output(["git", *(["--no-replace-objects"] if literal else []), *args], cwd=root)
    index={}
    for row in git("ls-tree","-rz",rev).split(b"\0"):
        if row:
            item,path=row.split(b"\t",1);mode,kind,oid=item.decode().split()
            if mode=="100644" and kind=="blob":index[path.decode()]=oid
    def read(path):
        if safe(path) not in index:raise ValueError(f"untracked, symlinked or missing production input: {path}")
        return json.loads(git("cat-file","blob",index[path]))
    registry=read(REGISTRY)
    if registry["version"]!=1:raise ValueError("unknown production registry version")
    native={};refs=set(registry["reference_sources"])
    film_fixture = registry.get("whole_film_fixture_inputs", [])
    fixture_prefix = "fixtures/whole_film/"
    if (not isinstance(film_fixture,list) or not all(isinstance(p,str) and safe(p).startswith(fixture_prefix)
                                                    and p in index for p in film_fixture)
            or len(film_fixture)!=len(set(film_fixture))
            or set(film_fixture)!={p for p in index if p.startswith(fixture_prefix) and p!=WHOLE_FILM_FIXTURE_DOC}):
        raise ValueError("whole-film fixture inputs must be explicitly registered tracked data")
    fixture_inputs = set(film_fixture)
    # An embedded cue recipe is only a graph dependency, not an independent
    # runnable and not exempt as reference data. Preserve the orphan check.
    for path in fixture_inputs:
        if path.endswith(".production.json"):
            cue = read(path)
            if (cue.get("format") != "nw13.production" or cue.get("rendering",{}).get("work_profile") != "production-v1"
                    or any(cue.get(k) not in fixture_inputs for k in ("geometry", "scene"))
                    or any(not isinstance(cue.get(k),str) or not safe(cue[k]).startswith(fixture_prefix)
                           or cue[k] in index for k in ("graph","song"))):
                raise ValueError("invalid embedded-only whole-film fixture recipe")

    film=registry.get("whole_film")
    if film is not None and any(i.startswith("nw20.") for i in registry["native"]):
        raise ValueError("whole-film inventory must not register standalone Cube roles")
    cube=_whole_film(film,read,index,refs) if film is not None else None
    for identifier,rule in registry["native"].items():
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,62}",identifier) or identifier.endswith(".") or identifier.split(".")[0] in {"con","prn","aux","nul",*[f"com{i}" for i in range(1,10)],*[f"lpt{i}" for i in range(1,10)]}:
            raise ValueError("invalid portable production identifier")
        path=rule["manifest"];doc=read(path)
        if doc.get("id")!=identifier or doc.get("format")!="nw13.production" or doc.get("rendering",{}).get("work_profile")!="production-v1":
            raise ValueError(f"invalid registered native production: {path}")
        authority=rule.get("graph_authority")
        derived = authority == "derived-from-tracked-json"
        if authority not in ("imported","authored-graph-with-reference-only-scene-and-geometry",
                             "derived-from-tracked-json"):
            raise ValueError("declare whether JSON inputs generate the graph or are reference metadata")
        graph=safe(doc["graph"])
        if derived and (graph in index or not graph.endswith(".nwgraph")):
            raise ValueError("a derived graph must have a distinct, untracked logical .nwgraph path")
        imported = authority == "imported" or derived
        roles={path:"production-manifest",safe(doc["song"]):"runtime-song",
               safe(doc["geometry"]):"import-geometry" if imported else "reference-metadata",
               safe(doc["scene"]):"import-scene" if imported else "reference-metadata"}
        if not derived:roles[graph]="runtime-graph"
        elif graph in roles:raise ValueError("derived graph collides with tracked source")
        for extra in rule.get("additional_inputs",[]):
            if not isinstance(extra,dict) or set(extra)!={"path","role"} or extra["role"]!="reference-metadata" or safe(extra["path"]) in roles:
                raise ValueError("additional inputs must explicitly be reference-metadata until a runtime adapter consumes them")
            roles[extra["path"]]=extra["role"]
        if any(p not in index for p in roles):raise ValueError(f"missing tracked dependency for {identifier}")
        native[identifier]={"id":identifier,"manifest":path,"inputs":{p:index[p] for p in sorted(roles)},
                            "graph_authority":authority,"input_roles":roles}
    default=registry["current"]
    if default not in native:raise ValueError("current native target is not registered")
    all_inputs={p for item in native.values() for p in item["inputs"]}
    cube_inputs=set(cube["inputs"]) if cube else set()
    for path in index.keys()-all_inputs-cube_inputs-fixture_inputs:
        if path.endswith(".production.json") and (path not in refs or read(path).get("rendering",{}).get("work_profile")=="production-v1"):
            raise ValueError(f"register new production before publishing a runnable: {path}")
    sample_inputs=set()
    if any(p.startswith(("samples/","fixtures/release-samples/")) for p in paths):
        import release_samples
        sample_inputs=release_samples.owned(release_samples.catalog(root,rev))
    for path in paths:
        if path not in all_inputs|cube_inputs|refs|fixture_inputs|sample_inputs and (path.startswith("productions/") or path.endswith((".nwgraph",".song.json",".production.json"))):
            raise ValueError(f"unregistered authored input (add target or explicitly classify reference): {path}")
    hit=[k for k,v in native.items() if set(paths)&set(v["inputs"])]
    # Include each overlapping native consumer, including changes to inputs shared by
    # two different productions. Only the primary entry gets the legacy root launcher.
    selected=sorted(hit or native,key=lambda k:(k!=default,k))
    targets=[native[k] for k in selected]
    return targets,set().union(*(set(v["inputs"]) for v in targets))-refs,cube


def _whole_film(rule, read, index, refs):
    fields={"id","graph","shots","score","titles","evidence"}
    if (not isinstance(rule,dict) or (set(rule)-{"outro_glyphs","profiles"})!=fields
            or rule["id"]!="nw20.the_cube" or rule["graph"]!="productions/nw20/the_cube.nwgraph"
            or rule["score"] not in ("productions/nw20/the_cube.song.json","productions/nw20/the_cube_b.song.json")
            or rule["titles"]!="productions/nw20/title-layers.json"
            or not isinstance(rule["shots"],list) or len(rule["shots"])!=15
            or rule["evidence"]!=["docs/nw20/playback.md","docs/nw20/score.md","docs/nw20/timeline.json",
                                  *([CUBE_PROFILE_GUIDE] if "profiles" in rule else [])]):
        raise ValueError("invalid whole-film production registry")
    if "profiles" in rule and (rule["profiles"]!=list(CUBE_EXTENTS)
            or "outro_glyphs" not in rule or rule["score"]!="productions/nw20/the_cube_b.song.json"):
        raise ValueError("whole-film profiles require the complete ordered native set and approved B composition")
    roles={}
    def add(path,role):
        if safe(path) not in index or path in roles or path in refs:
            raise ValueError(f"untracked, repeated or reference-only whole-film input: {path}")
        roles[path]=role
    add(rule["graph"],"runtime-graph")
    add(rule["score"],"runtime-score")
    if rule["score"] == "productions/nw20/the_cube_b.song.json":
        # The trusted legacy delivery bridge overlays only tools/ci onto
        # historical source trees. Require the v4 helper only for a v4 target.
        import sys
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
        import audio_trajectory
        for name,_,_,_ in audio_trajectory.chunk_plan(read(rule["score"])):
            add(str(PurePosixPath(rule["score"]).parent / name), "runtime-score-controls")
    add(rule["titles"],"runtime-title-masks")
    if "outro_glyphs" in rule:
        if rule["outro_glyphs"] != "productions/nw20/outro-glyphs.json":
            raise ValueError("invalid whole-film outro glyph data path")
        add(rule["outro_glyphs"], "runtime-outro-glyphs")
    for path in rule["shots"]:
        if not isinstance(path,str) or not re.fullmatch(r"productions/nw20/c_[a-z0-9_]+\.production\.json",path):
            raise ValueError("invalid whole-film shot data path")
        stem=path.removesuffix(".production.json");doc=read(path)
        # Existing authoring settings and geometry stay reusable inputs only.
        # The former graph and shot-local score do not generate runnable roles.
        if (doc.get("format")!="nw13.production" or doc.get("id")!="nw20."+PurePosixPath(stem).name
                or doc.get("rendering",{}).get("work_profile")!="production-v1"
                or any(doc.get(kind)!=stem+"."+kind+".json" for kind in ("geometry","scene"))):
            raise ValueError(f"invalid whole-film shot data: {path}")
        add(path,"clip-operator-input")
        for kind in ("geometry","scene"):
            add(doc[kind],"clip-"+kind)
    for path in rule["evidence"]:
        add(path,"reference-evidence")
    return {**({"profiles":rule["profiles"]} if "profiles" in rule else {}),
            "id":rule["id"],"graph":rule["graph"],"inputs":{p:index[p] for p in sorted(roles)},
            "input_roles":roles}


def select(paths, root=ROOT, rev="HEAD"):
    """Existing standalone native producer interface (never selects a whole film)."""
    native,inputs,_=resolve(paths,root,rev)
    return native,inputs
