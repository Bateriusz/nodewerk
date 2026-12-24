"""Strict role ownership for self-enrolling release films in an immutable Git tree.

Sources are never recursively admitted. The sample author declares every local
file, while the central *accepted* score and its controls have fixed ownership.
"""
from functools import lru_cache
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess

if __package__:
    from . import catalog_blobs
else:
    import catalog_blobs

FIXTURE = "chromatic-transit"
MEDIA_FIXTURE = "chromatic-media"
SOLID_SURFACE_FIXTURE = "solid-surface"
PROJECTED_FIXTURE = "projected-material"
SCREEN_LAYERS_FIXTURE = "screen-layers"
JOINT_FIXTURE = "joint-material-layers"
BUNT_FIXTURE = "candytron-bunt-mixed"
BUNT_NATIVE_HELPER = "tools/ci/bunt_film_native.py"
THETA_NATIVE_HELPER = "tools/ci/theta_film_native.py"
BUNT_PROOF_INPUTS = frozenset({"samples/candytron-opening/bunt.nwgraph",
                              "fixtures/release-samples/joint-material-layers/stock.nwgraph"})
POSTLIGHT_FIXTURE = "layered-solid-material"
JOINT_NATIVE_HELPER = "tools/ci/joint_material_native.py"
POSTLIGHT_NATIVE_HELPER = "tools/ci/layered_material_native.py"
FIXTURES = {FIXTURE, MEDIA_FIXTURE, SOLID_SURFACE_FIXTURE, PROJECTED_FIXTURE, SCREEN_LAYERS_FIXTURE, JOINT_FIXTURE, POSTLIGHT_FIXTURE}
JOB = "windows-release-samples"
ROLE = "editable-release-samples.v1"
SCORES = {
    "galloping-horse": ("productions/nw24/score/galloping_horse.song.json",
        "e47a38f46f6c90cc404092eb0e7cea21aa4efa0a17c6d9a2cd156d5f9facbc99",11717632),
    "black-hole-gargantua": ("productions/nw25/gargantua.song.json",
        "55eecdf5cfba90c80644f193dfde3a5579e6787ba1c6e93104cb6fc93b5b90b8",21702113),
    "in-walks-barbarella": ("productions/nw26/nw26.song.json",
        "a2d0db4cbc306138b789a4e97fda983aee40ded82552bd124a97fab0d39b4c4a",10939392),
    **{slug: (f"fixtures/release-samples/{slug}/step.song.json",
               "bf44bd3a2c13f93e7068c71c48b1ac47c88cd4cc27169f689421a7c12b834c9e",12000)
       for slug in sorted(FIXTURES)}}
# Explicit opt-in; these are authored local scores, not accepted central audio.
LOCAL_SCORES = frozenset({"theta", "nw45-stairwell", "debris-village-study", "candytron",
                          "candytron-opening", BUNT_FIXTURE})
# The raster integration witness uses its own authored marker endpoint.
FIXTURES.add(BUNT_FIXTURE)
SOURCE_ONLY_INPUTS = frozenset({"fixtures/release-samples/point-shadow/neutral-stock.nwgraph"})
LOCAL_SCORE_FIELDS = {"format", "version", "tick_rate_hz", "duration_ticks", "instruments",
                      "patterns", "tracks", "automation", "budget"}
FIELDS = {"children": {".nwgraph"}, "titles": {".json"}, "docs": {".md"},
          "tools": {".py", ".ps1"}, "evidence": {".json", ".md", ".png", ".mp4", ".gif", ".webp", ".txt"}}
RUNTIME = {"graph","children","titles","score","control"}
# Exact default Windows setup closure. It uses no hardware capture, trial
# tooling or unrelated example scripts from tools/nw01.
PINNED_SETUP_INPUTS = (
    ".github/actions/windows-build/action.yml",
    "benchmarks/toolchain-manifest.v1.json",
    "tools/nw01/bootstrap-windows.ps1", "tools/nw01/enter-build-env.ps1",
    "tools/nw01/doctor.ps1", "tools/nw01/Nw01.Windows.psm1",
    "tools/nw01/toolchain-sources.json", "tools/nw01/tool-version-identities.json",
    "tools/ci/portable_cache_key.py", "tools/ci/profile_command.py", "tools/ci/profiling.py",
)
SAMPLE_DELIVERY_INPUTS = (
    "tools/nw11_pe_dependencies.py", "tools/ci/cube_delivery.py", "tools/ci/whole_film_proof.py",
    "tools/ci/release_samples.py", "tools/ci/release_sample_delivery.py",
    "tools/ci/production_targets.py", "tools/ci/catalog_blobs.py", "tools/ci/product_plan.py", "tools/ci/payload.py",
    "tools/ci/solid_surface_shader_verify.py", "tools/ci/solid_surface_dxil_validator.cc",
    "tools/ci/raster_shader_verify.py", "tools/ci/debris_retained_native.py", BUNT_NATIVE_HELPER,
    "tools/ci/native_wait_observation.py",
    "tools/ci/film_shader_roles.py", "tools/ci/film_role_demand.py", POSTLIGHT_NATIVE_HELPER,
    "tools/ci/point_shadow_shader_verify.py",
)
SHARED = ("tools/nodewerkc.py","tools/nw20*.py","tools/nw02*.py","tools/nw03*.py","tools/nw05*.py","tools/nw06*.py",
          "tools/nw07*.py","tools/nw08*.py","tools/nw13*.py","tools/film_*.py","tools/audio_*.py",
          "tools/geometry_dag.py","tools/nwp_package.py","tools/nwp_raster*.py","tools/nwp_retained.py","tools/nwp_retained_v3.py","tools/nwp_retained_v4.py","tools/nwp_retained_v7.py","tools/nwp_retained_v8.py","tools/nwp_retained_v12.py","tools/nwp_retained_outward.py","tools/nwp_retained_v12_schedule.py","tools/nwp_retained_procedural.py","tools/nwp_retained_spatial.py","tools/schema_validator.py","schemas/nw13*","schemas/nw06*",
          "CMakeLists.txt","CMakePresets.json","cmake/**","include/**","src/core/**","src/platform/**",
          "src/cube/**","src/whole_film/**","src/graph/**","src/player/**","src/package/**","src/audio/**",
          "src/studio/**","shaders/nw06/**","shaders/nw13/**","shaders/nw20/**","shaders/cube/**","shaders/display_fixture.hlsl",
          ".gitattributes", *PINNED_SETUP_INPUTS, *SAMPLE_DELIVERY_INPUTS)
# These nonshipping references use the existing core/Debris native caller.
# An isolated helper/control edit must not leave that required step unselected.
DEBRIS_NATIVE_INPUTS = frozenset((
    "tools/ci/debris_clothing_native.py", "tools/ci/debris_sampled_init.py",
    "tests/test_nw06_retained_clothing_native.py", "tests/test_nw06_retained_sampled_native.py",
    "fixtures/nw06/retained-sampled/proposed-neutral.nwgraph",
    "fixtures/nw06/retained-sampled/proposed-source.nwgraph",
    "fixtures/nw06/retained-sampled/proposed-source-edited.nwgraph",
    "fixtures/nw06/retained-sampled/sampled-controls.json",
))
def need(value,message):
    if not value:
        raise ValueError(message)
def git(root,*args):
    return subprocess.check_output(["git","-C",str(root),*args])
def sha(data):
    return hashlib.sha256(data).hexdigest()

def authenticated_pr_base(root, merge, advertised_base, head, *, event=None):
    """Authenticate the real first parent, not the possibly stale PR payload.

    Only forward movement on the target branch's first-parent history is
    admissible. A side-branch ancestor, one-parent merge, wrong head, foreign
    change of target, ahead payload or stale fork never qualifies.
    """
    need(all(isinstance(x,str) and re.fullmatch(r"[a-f0-9]{40}",x)
             for x in (merge,advertised_base,head)), "invalid authenticated PR source")
    parents=git(root,"rev-list","--parents","-n","1",merge).decode().split()
    need(len(parents)==3 and parents[0]==merge and parents[2]==head,
         "authenticated PR merge must have exactly two parents and the exact head second")
    actual_base=parents[1]
    if event is not None:
        pr=event.get("pull_request") or {}
        target=pr.get("base") or {}
        source=pr.get("head") or {}
        target_repo=(event.get("repository") or {}).get("full_name")
        need(target_repo and target.get("ref")=="main"
             and (target.get("repo") or {}).get("full_name")==target_repo
             and target.get("sha")==advertised_base and source.get("sha")==head,
             "authenticated PR target must match the runner event")
        if advertised_base!=actual_base:
            need((source.get("repo") or {}).get("full_name")==target_repo,
                 "stale authenticated PR event base is permitted only for same-repository PRs")
    history=git(root,"rev-list","--first-parent","refs/remotes/origin/main").decode().splitlines()
    need(actual_base in history and advertised_base in history
         and history.index(actual_base)<=history.index(advertised_base),
         "authenticated PR bases must be on ordered origin/main first-parent history")
    return actual_base
def pairs(values):
    result={}
    for key,value in values:
        need(key not in result, "duplicate JSON field: "+key)
        result[key]=value
    return result
def load(raw):
    return json.loads(raw,object_pairs_hook=pairs)
def folder(slug):
    return ("fixtures/release-samples/" if slug in FIXTURES else "samples/")+slug+"/"
def name_ok(name):
    if name in (".gitattributes",".gitignore"):return True
    if not isinstance(name,str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._/-]*",name):
        return False
    return all(part and not part.startswith(".") and not part.endswith((".", " "))
               and not re.fullmatch(r"(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?",part,re.I)
               for part in name.split("/"))

def local_score_end(song):
    """Validate local score authority; the ordinary compiler validates musical data."""
    need(isinstance(song,dict) and set(song)<=LOCAL_SCORE_FIELDS
         and song.get("format")=="nw13.instrument-sequence"
         and type(song.get("version")) is int and song["version"]==2
         and type(song.get("tick_rate_hz")) is int and song["tick_rate_hz"]==48000
         and type(song.get("duration_ticks")) is int and song["duration_ticks"]>0,
         "invalid sample-local score format, version, clock or fields")
    return song["duration_ticks"]


def local_score_name(name):
    # Match the composer's portable sibling grammar, in addition to the
    # catalog's portable destination rules.
    return (isinstance(name,str) and name_ok(name) and len(name)<=112 and name.endswith(".song.json")
            and re.fullmatch(r"[a-z][a-z0-9_]{0,63}(?:[-.][a-z0-9_]+)*",name) is not None)


def catalog(root,revision="HEAD"):
    root=Path(root).resolve()
    if isinstance(revision, str) and ":" not in revision and catalog_blobs.literal_eligible(root):
        tree=catalog_blobs.literal_git(root,"rev-parse","--verify",revision+"^{tree}").decode("ascii").strip()
        if catalog_blobs.OID.fullmatch(tree):
            return _catalog(root,tree,True)
    # Only content-addressed trees are cached; never cache mutable branch names.
    tree=git(root,"rev-parse","--verify",revision+"^{tree}").decode().strip()
    return _catalog(root,tree)

@lru_cache(maxsize=12)
def _catalog(root,tree,literal=False):
    if literal:
        with catalog_blobs.LiteralBlobs(root) as read_blob:
            return _read_catalog(root,tree,literal=True,read_blob=read_blob)
    return _read_catalog(root,tree)


def _read_catalog(root,tree,*,literal=False,read_blob=None):
    tree_git=catalog_blobs.literal_git if literal else git
    if read_blob is None:
        read_blob=lambda oid:git(root,"cat-file","blob",oid)
    patterns=["samples","fixtures/release-samples",JOINT_NATIVE_HELPER,*[s.rsplit("/",1)[0] for s,_,_ in SCORES.values()]]
    index={}
    for row in tree_git(root,"ls-tree","-rz",tree,"--",*patterns).split(b"\0"):
        if row:
            meta,name=row.split(b"\t",1); mode,kind,oid=meta.decode().split()
            index[name.decode()]=(mode,kind,oid)
    def blob(path):
        item=index.get(path)
        need(item and item[0] in ("100644","100755") and item[1]=="blob","untracked/linked sample source: "+path)
        return item[2]
    targets={}
    known=tuple(folder(s) for s in (*SCORES,*sorted(LOCAL_SCORES)))
    for path in index:
        if path.startswith(("samples/","fixtures/release-samples/")):
            need(path in SOURCE_ONLY_INPUTS or path.startswith(known),"unrecognized release sample root: "+path)
            if path in SOURCE_ONLY_INPUTS:blob(path)
    for slug in (*SCORES,*sorted(LOCAL_SCORES)):
        prefix=folder(slug)
        local_score=slug in LOCAL_SCORES
        local={p for p in index if p.startswith(prefix)}
        if not local:continue
        if slug==JOINT_FIXTURE:
            blob(JOINT_NATIVE_HELPER)
        mf=prefix+"delivery.json"
        doc=load(read_blob(blob(mf)))
        fields={"version",*FIELDS}
        if local_score:fields.add("score")
        need(isinstance(doc,dict) and set(doc)==fields and type(doc["version"]) is int
             and doc["version"]==(2 if local_score else 1),"invalid release enrollment: "+mf)
        if local_score:
            declaration=doc["score"]
            need(isinstance(declaration,dict) and set(declaration)=={"source","sha256"}
                 and local_score_name(declaration["source"])
                 and isinstance(declaration["sha256"],str)
                 and re.fullmatch(r"[a-f0-9]{64}",declaration["sha256"]) is not None,
                 "invalid sample-local score declaration")
            score=prefix+declaration["source"]; nwas=declaration["sha256"]
            end=local_score_end(load(read_blob(blob(score))))
        else:
            score,nwas,end=SCORES[slug]
        graph=prefix+slug+".nwgraph"
        sources={}; dests=set()
        def add(path,role,name):
            need(name_ok(name) and path not in sources and name.casefold() not in dests,
                 "unsafe, duplicate or colliding source destination: "+str(name))
            folded=name.casefold()
            if local_score:
                need(not any(folded.startswith(d+"/") or d.startswith(folded+"/") for d in dests),
                     "file/directory collision in sample destination: "+name)
                if role in {"children","titles"}:
                    need(len(name)<=112 and re.fullmatch(r"[a-z][a-z0-9_]{0,63}(?:[-.][a-z0-9_]+)*",name),
                         "unsafe composition peer: "+name)
            sources[path]={"role":role,"name":name,"blob":blob(path)}
            dests.add(name.casefold())
        add(mf,"manifest","delivery.json"); add(graph,"graph",slug+".nwgraph")
        for config in (".gitattributes",".gitignore"):
            if prefix+config in local:add(prefix+config,"repo-metadata",config)
        for role,extensions in FIELDS.items():
            items=doc[role]
            need(isinstance(items,list) and all(name_ok(n) for n in items),"invalid names for "+role)
            for name in items:
                path=PurePosixPath(name)
                need(path.suffix.lower() in extensions and
                    ((name.startswith("evidence/") or (len(path.parts)==1 and path.suffix==".json")) if role=="evidence" else len(path.parts)==1),
                    "invalid file for "+role+": "+name)
                add(prefix+name,role,name)
        need(doc["children"] and "README.md" in doc["docs"] and
             (slug in FIXTURES or "build.ps1" in doc["tools"]),
             "sample needs editable child, README and documented build route")
        add(score,"score",PurePosixPath(score).name)
        song=load(read_blob(blob(score)))
        need(song.get("duration_ticks")==end and song.get("tick_rate_hz")==48000,"approved score clock changed")
        if not local_score and slug not in FIXTURES:
            blocks=song.get("blocks")
            need(song.get("format")=="nw20.procedural-trajectory-score" and isinstance(blocks,list) and blocks
                 and blocks==[f"sopho-b-control-{i:02d}.json" for i in range(len(blocks))],
                 "invalid procedural score control inventory")
            for name in blocks:add(score.rsplit("/",1)[0]+"/"+name,"control",name)
        need(local=={p for p in sources if p.startswith(prefix)},"unclassified sample project file: "+str(sorted(local-set(sources))))
        targets[slug]={"inputs":sources,"graph":graph,"score":score,"score_sha256":nwas,"end":end}
    return targets

def owned(catalog):
    return {p for item in catalog.values() for p in item["inputs"] if p.startswith(("samples/","fixtures/release-samples/"))}

def require_local_continuity(root, base, revision):
    """An authenticated prior v2 enrollment cannot vanish even on diff failure."""
    prior=catalog(root,base)
    current=catalog(root,revision)
    lost=(set(prior)&LOCAL_SCORES)-set(current)
    need(not lost,"removed sample-local enrollment: "+", ".join(sorted(lost)))


def removed_inputs(catalog_now,paths,root,base):
    """Only a provably owned old path can disappear during a normal project edit.

    Removing the complete sample or merely guessing a path under its prefix
    cannot bypass registration. The remaining project must pass normal
    admission against the current tree.
    """
    current=owned(catalog_now)
    old_paths={p for p in paths if p.startswith(("samples/","fixtures/release-samples/"))
               and p not in current and p not in SOURCE_ONLY_INPUTS}
    if not old_paths:return {}
    if not base:raise ValueError("unregistered or removed release sample input")
    try:
        prior=catalog(root,base)
    except (ValueError,subprocess.CalledProcessError) as error:
        raise ValueError("cannot prove ownership of unregistered or removed release sample input") from error
    removed={p:slug for slug in catalog_now if slug in prior
             for p in old_paths if p in prior[slug]["inputs"] and p.startswith(folder(slug))}
    need(set(removed)==old_paths,"unregistered or removed release sample input")
    return removed

# Only graph-declared uses consume these optional operator implementations. The
# generic compiler/runtime and CI producer remain in the broad SHARED closure.
OPERATOR_SOURCES = {"tools/section_loft.py": "nw.geom.section_loft"}

@lru_cache(maxsize=256)
def _declared_operators(root, oid):
    import sys
    compiler_dir = str(Path(__file__).resolve().parents[1])
    if compiler_dir not in sys.path:
        sys.path.insert(0, compiler_dir)
    import nw03_compiler
    # Parse the authenticated Git blob. A comment, label or parameter merely
    # naming the operator is not a dependency, and the worktree is not input.
    raw = git(root, "cat-file", "blob", oid).decode("utf-8-sig")
    graph, diagnostics = nw03_compiler.parse_graph_text(raw)
    need(graph is not None and not diagnostics, "invalid editable graph in operator dependency scan: " + oid)
    return frozenset(node.operator_id for node in graph.nodes.values())

def select(catalog,paths,*,comprehensive=False,explicit=False,root=None):
    from fnmatch import fnmatchcase
    if explicit:return {}
    shared=comprehensive or any(any(fnmatchcase(p,pat) for pat in SHARED) for p in paths)
    changed=set(paths)
    deps={OPERATOR_SOURCES[p] for p in changed if p in OPERATOR_SOURCES}
    repo=Path(root or Path(__file__).resolve().parents[2]).resolve()
    def uses_operator(target):
        return bool(deps) and any(deps.intersection(_declared_operators(repo,item["blob"]))
            for item in target["inputs"].values() if item["role"] in ("graph", "children"))
    return {s:t for s,t in catalog.items() if shared or changed.intersection(t["inputs"])
            or (s==BUNT_FIXTURE and changed.intersection(BUNT_PROOF_INPUTS))
            or (s=="debris-village-study" and changed.intersection(DEBRIS_NATIVE_INPUTS))
            or (s=="theta" and THETA_NATIVE_HELPER in changed)
            or uses_operator(t)}

# Keep the Bunt and Theta native reader affinity; other samples are independent.
# This is a conservative structural weight, not a measured runtime prediction.
SHARD_JOB = "windows-release-samples-extra"
SHARD_ROLES = {key: ROLE + "." + key for key in ("a", "b")}

def engine_fixture(slug, target):
    """Only integration fixtures, never a public demo or actual Bunt source replay."""
    return slug != BUNT_FIXTURE and (slug in FIXTURES or target.get("fixture_only") is True)


def partition(targets):
    native = sorted(set(targets) & {BUNT_FIXTURE, "theta"})
    units = [(2 * len(native), native)] if native else []
    units.extend((2 if slug == JOINT_FIXTURE else 1, [slug])
                 for slug in sorted(set(targets) - set(native)))
    buckets = [[], []]
    weights = [0, 0]
    for weight, slugs in sorted(units, key=lambda row: (-row[0], row[1])):
        index = min(range(2), key=lambda i: (weights[i], i))
        buckets[index].extend(slugs)
        weights[index] += weight
    return tuple({slug: targets[slug] for slug in sorted(bucket)} for bucket in buckets)

def selected_shard(plan, shard):
    need(shard in SHARD_ROLES and plan["jobs"].get(SHARD_JOB) is True,
         "unselected release sample shard")
    subset = partition(plan["release_samples"])[0 if shard == "a" else 1]
    need(bool(subset), "empty required release shard")
    return subset
