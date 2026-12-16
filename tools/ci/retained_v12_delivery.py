"""Closed linked RDL12 replay authority and receipt joins (no exporter switches)."""
from hashlib import sha256
from io import BytesIO
import json
import math
from zipfile import ZipFile
import re
import time

ROLE = "retained_rdl12_tables_programs_v1"
FORMAT = "nodewerk.retained-rdl12-table-program-replay"
HISTORICAL_FORMAT = "nodewerk.historical-linked-replay"
POINT = "point_shadow_programs"
QUAD = "quad_fracture_programs"
SAMPLED = "retained_sampling_programs"
_COMMON_FORMATS = {POINT:"nodewerk.point-shadow-program-replay",QUAD:"nodewerk.quad-fracture-program-replay"}
_CODE_HASHES = {"linux_dxil_sha256","canonical_ir_sha256"}
_HEX40 = re.compile(r"[0-9a-f]{40}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_ACTION = re.compile(r"[1-9][0-9]{0,19}")
_RECORD_HASHES = {"table_sha256","recipe_sha256","root_sha256","hlsl_sha256",
                  "windows_dxil_sha256","linux_dxil_sha256","canonical_ir_sha256"}
_RECORD_IDS = {"owner","recipe","resource","root","slot","local_slot"}
_RECORD_FIELDS = _RECORD_HASHES | _RECORD_IDS | {"ordinal","upload","dispatch","occurrences"}

_HISTORIC = {
    "repository":"Bateriusz/nodewerk", "source":"22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3",
    "tree":"517bffb7430d3fb124ad2ed2c92f8c946f27ae96", "run":"49661930456", "attempt":"1",
    "target":"sample.theta", "profile":"FHD",
    "plan":"6dbdebbfbc144bcb942c5a77b15afe4add75e5647be6fd1155643ba75e17259c",
    "receipt_sha256":"5185706d1ba8a1adbf8e312736a2443ff8ca45c58b0f57860bba0b24bcd494ba",
    "artifact":{"id":"16939254849","sha256":"08fd37cb18d3e5139ba9eb89b994c7456ddbd78538104ac456ca12603904107b"},
    "verifier_job":"152987150523",
    "graph_sha256":"12bbee5bc0d8bf049ef6ccbcba60a220ec314c120731e82e423e2737f9d8de79",
    "package_sha256":"ac4a82d6527fa3d14c04782eb000aa30fee3bc1365c7f1de5fbd2f5460f09aaf",
    "pe_sha256":"0bc8a886569224bc1e5dad9e23da69d37c3f7ec9f5225907bed5eed893338e8d",
    "manifest_sha256":"492127d44c951379d06fa8654339d06cbec848d209b9236eea00f91500c1600e",
}
_FILES = frozenset(("graph_sha256","package_sha256","pe_sha256","manifest_sha256"))
_KEYS = frozenset(("repository","source","tree","run","attempt","target","profile","plan","receipt_sha256","artifact"))
_BINDING = _KEYS | _FILES


def need(ok, reason):
    if not ok:
        raise ValueError("linked RDL12 replay: " + reason)


def _matches(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _sha(data):
    return sha256(data).hexdigest()


def artifact_identity(row):
    need(type(row) is dict and {"id","sha256"} <= row.keys() <= {"id","sha256","index_sha256"}
         and _matches(_ACTION,row["id"])
         and all(_matches(_HEX64,row[k]) for k in row if k!="id"),
         "missing authenticated original ZIP identity")
    return dict(row)


def _validate_binding(row):
    need(type(row) is dict and set(row)==_BINDING and row["repository"]=="Bateriusz/nodewerk"
         and all(_matches(_HEX40,row[k]) for k in ("source","tree"))
         and all(_matches(_ACTION,row[k]) for k in ("run","attempt"))
         and all(_matches(_HEX64,row[k]) for k in _FILES | {"plan","receipt_sha256"})
         and type(row["target"]) is str and row["target"] and row["profile"] in ("FHD","QHD","UHD"),
         "invalid confirmed source/plan/profile and sealed-members binding")
    artifact_identity(row["artifact"])


def bind_current(checked, *, target, profile, receipt_raw, graph_member, graph_raw, package_raw, pe_raw, manifest_raw):
    """Call only from an already authenticated plan/checkout and original archive receiver."""
    need(type(checked) is dict and checked.keys() >= _KEYS, "external original replay authority was not forwarded")
    actor={k:checked[k] for k in _KEYS}
    need(actor["target"]==target and actor["profile"]==profile
         and actor["receipt_sha256"]==_sha(receipt_raw), "foreign plan profile or sealed receipt")
    receipt=json.loads(receipt_raw)
    need(type(receipt) is dict and type(receipt.get("target")) is dict
         and receipt["target"].get("id")==target
         and all(receipt.get(k)==actor[k] for k in ("repository","source","tree","run","attempt","plan")),
         "sealed producer receipt does not bind the checked source plan")
    actor["artifact"]=artifact_identity(actor["artifact"])
    need(actor["source"]!=_HISTORIC["source"] and actor["artifact"]["id"]!=_HISTORIC["artifact"]["id"]
         and actor["artifact"]["sha256"]!=_HISTORIC["artifact"]["sha256"],
         "historical source or ZIP cannot qualify a current producer")
    verified={**actor,"graph_sha256":_sha(graph_raw),"package_sha256":_sha(package_raw),
              "pe_sha256":_sha(pe_raw),"manifest_sha256":_sha(manifest_raw)}
    _validate_binding(verified)
    inventory=receipt.get("files")
    need(type(graph_member) is str and graph_member.startswith("source/") and
         re.fullmatch(r"source/[A-Za-z0-9._-]+[.]nwgraph",graph_member) is not None
         and type(inventory) is dict and all(inventory.get(name)==verified[field] for name,field in (
             (graph_member,"graph_sha256"),(profile+"/film.nwp","package_sha256"),
             (profile+"/nodewerk-player.exe","pe_sha256"),(profile+"/composition.json","manifest_sha256"))),
         "reopened source/package/PE/manifest differs from sealed producer inventory")
    return verified


def historical_member_check(authenticated_origin, zip_bytes, *, target, profile, receipt_raw, graph_raw,
                            package_raw, pe_raw, manifest_raw, read_source):
    """Authenticate and compare the actual original archive in this read-only call."""
    keys=_KEYS | {"verifier_job"}
    need(type(authenticated_origin) is dict and set(authenticated_origin)==keys
         and all(authenticated_origin[k]==_HISTORIC[k] for k in keys)
         and type(zip_bytes) is bytes and len(zip_bytes)==7425584
         and _sha(zip_bytes)==_HISTORIC["artifact"]["sha256"],
         "not the separately authenticated historical run/attempt/artifact")
    need((target,profile)==(_HISTORIC["target"],_HISTORIC["profile"]),
         "historical original profile differs")
    outer=(("receipt.json","receipt_sha256",receipt_raw),("source/theta.nwgraph","graph_sha256",graph_raw),
           ("FHD/film.nwp","package_sha256",package_raw),("FHD/nodewerk-player.exe","pe_sha256",pe_raw),
           ("FHD/composition.json","manifest_sha256",manifest_raw))
    with ZipFile(BytesIO(zip_bytes)) as original:
        need(all(type(raw) is bytes and _sha(raw)==_HISTORIC[key] and original.read(name)==raw
                 for name,key,raw in outer), "historical original sealed bytes differ")
        sources=[row for row in original.infolist() if row.filename.startswith("source/")]
        need(sources and len(sources)<=64 and sum(row.file_size for row in sources)<2<<20,
             "unexpected historical original source roster")
        need(all(not row.is_dir() and read_source(row.filename.removeprefix("source/"),row.file_size)
                 ==original.read(row) for row in sources), "historical original source member differs")


def project_common(film,model,lowered):
    """Derive exact Common cue identities and SHDR slots from admitted source."""
    from point_shadow_shader_verify import source_demands as point, SELECTED_MARKERS
    from quad_fracture_shader_verify import source_demands as quad
    import film_point_shadow_casters as casters
    import film_quad_fracture as fracture

    frame,shaders=lowered[3],lowered[5]
    point_demands,overlay=point(film,frame,shaders)
    quad_demands=quad(film,frame,shaders)
    expected={}
    shared_keys,shared_slots=set(),set()
    for role,rows in ((POINT,[*point_demands,None] if point_demands else []),(QUAD,quad_demands)):
        if not rows:
            continue
        records,programs=[],{}
        distinct,primary,reused=0,0,0
        for demand in rows:
            slot=overlay if demand is None else demand.slot
            entry="FilmCompose" if demand is None else demand.entry
            code,actual=shaders[slot-1],model.shaders[slot-1]
            need((actual.shader_id,actual.entry_point,actual.target,actual.family,actual.thread_group_x,
                  actual.thread_group_y,actual.thread_group_z)==(slot,entry,code.target,code.family,*code.thread_group),
                 "source-selected Common slot descriptor differs")
            key=code.hlsl_sha256,entry,code.target,code.family,tuple(code.thread_group)
            position=programs.setdefault(key,len(programs))
            if key not in shared_keys:
                distinct+=1
                primary+=int(entry=="CSMain")
                shared_keys.add(key)
            reused+=int(slot in shared_slots)
            shared_slots.add(slot)
            binding=None
            if demand is not None:
                authored=demand.authored
                binding=dict(cue=demand.cue,begin=authored.begin,end=authored.end,local_start=authored.local_start,
                             scene_resource=16+demand.cue,child_digest=authored.child_digest,root=authored.root)
                if role==POINT:
                    features=[f for f in authored.features if f.marker in SELECTED_MARKERS]
                    binding["policy_digest"]=next((f.binding_digest for f in features if f.name==casters.KEY),None)
                    if any(f.marker!=casters.MARKER for f in features):
                        binding["features"]=[[f.name,f.version,f.binding_digest] for f in features]
                else:
                    binding["recipe_sha256"]=next(f.binding_digest for f in authored.features if f.name==fracture.KEY)
            row=dict(slot=slot,entry=entry,binding=binding,hlsl_sha256=code.hlsl_sha256,windows_dxil_sha256=_sha(actual.blob))
            if role==POINT:
                row["expected_program"]=position
            records.append(row)
        metrics=dict(distinct_compiles=distinct,matched_slots=len(records))
        if reused or distinct!=len(programs):
            metrics.update(reused_slots=reused,reused_compile_keys=len(programs)-distinct)
        expected[role]=dict(programs=records,metrics=metrics)
        if role==POINT:
            expected[role].update(primary_compiles=primary,primary_comparisons=sum(r["entry"]=="CSMain" for r in records))
    return expected


def _seconds(value):
    return type(value) in (float,int) and math.isfinite(value) and value>=0


def validate_common_envelope(role, proof):
    numeric={"primary_compiles","primary_comparisons"} if role==POINT else set()
    need(role in _COMMON_FORMATS and type(proof) is dict and
         set(proof)=={"format","version","extent","source_digest","programs","metrics"} | numeric and
         proof["format"]==_COMMON_FORMATS[role] and type(proof["version"]) is int and proof["version"]==1 and
         type(proof["programs"]) is list and bool(proof["programs"]),
         "unknown Common replay envelope")
    metrics=proof["metrics"]
    counts={"distinct_compiles","matched_slots","peak_single_tool_rss_kib"}
    pairs={"reused_slots","reused_compile_keys"}
    permits=counts | {"wall_seconds_since_first_replay"}
    need(type(metrics) is dict and set(metrics) in (permits,permits | pairs) and
         all(type(metrics[k]) is int and metrics[k]>=0 for k in set(metrics)-{"wall_seconds_since_first_replay"}) and
         _seconds(metrics["wall_seconds_since_first_replay"]) and
         metrics["matched_slots"]==len(proof["programs"]) and metrics["distinct_compiles"]<=len(proof["programs"]),
         "invalid Common replay metrics")
    head={"slot","entry","binding","hlsl_sha256","windows_dxil_sha256"} | _CODE_HASHES
    if role==POINT:
        head.add("expected_program")
    need(all(type(row) is dict and set(row)==head and type(row["slot"]) is int and row["slot"]>0 and
         type(row["entry"]) is str and all(_matches(_HEX64,row[k]) for k in _CODE_HASHES |
             {"hlsl_sha256","windows_dxil_sha256"}) for row in proof["programs"]),
         "invalid Common replay slot record")
    return proof


def lower_current(document,film,atlas,extent):
    """Verification source policy, not an exporter; only renderer 16 selects typed geometry."""
    import nw20_whole_film as whole
    from nw06_export import raster_backend

    def leaf(child, size):
        if any(n.operator_id=="nw.render.retained_passes" and n.version=="16.0.0" for n in child.nodes.values()):
            import nw06_retained as retained
            from nw06_retained_v12_program import _lower_typed_for_neutral
            return _lower_typed_for_neutral(child,retained.read(child),size)
        return raster_backend(child).lower_program(child,extent=size)
    raster=whole.raster_inputs(film)
    if raster:
        return whole._lower_raster_program(document,film,atlas,extent,raster,_verified_leaf=leaf)
    return whole.lower_program(document,film,atlas,extent)


def project_record(demand, checked):
    return {"owner":demand.table, "ordinal":demand.ordinal, "recipe":demand.recipe, "resource":demand.resource,
            "root":demand.root,"slot":demand.shader.shader_id,"local_slot":demand.local_slot,
            "upload":demand.upload,"dispatch":demand.dispatch,
            "occurrences":[list(pair) for pair in demand.occurrences],
            "hlsl_sha256":demand.code.hlsl_sha256,"recipe_sha256":demand.recipe_sha256,
            "table_sha256":demand.table_sha256,"root_sha256":demand.root_sha256,
            "windows_dxil_sha256":demand.windows_dxil_sha256,
            **{k:checked[k] for k in ("linux_dxil_sha256","canonical_ir_sha256") if k in checked}}


def _validate_record(row):
    need(type(row) is dict and set(row)==_RECORD_FIELDS and
         all(type(row[k]) is int and row[k]>0 for k in _RECORD_IDS) and
         all(_matches(_HEX64,row[k]) for k in _RECORD_HASHES) and
         type(row["ordinal"]) is int and 0<=row["ordinal"]<=7 and row["local_slot"]==601+row["ordinal"] and
         type(row["upload"]) is int and type(row["dispatch"]) is int and 0<=row["upload"]<row["dispatch"] and
         type(row["occurrences"]) is list and row["occurrences"] and
         all(type(pair) is list and len(pair)==2 and type(pair[0]) is int and pair[0]>=0 and
             _matches(_HEX64,pair[1]) for pair in row["occurrences"]),
         "invalid typed owner/actual-slot replay record")


def make_receipt(binding, source, extent, records):
    result={"format":FORMAT,"version":1,"binding":binding,"source":source,
            "extent":list(extent),"records":records}
    return validate_receipt(result)


def validate_receipt(proof):
    need(type(proof) is dict and set(proof)=={"format","version","binding","source","extent","records"} and
         proof["format"]==FORMAT and type(proof["version"]) is int and proof["version"]==1 and
         type(proof["source"]) is str and _matches(_HEX64,proof["source"].removeprefix("sha256:v1:"))
         and proof["source"].startswith("sha256:v1:") and type(proof["extent"]) is list and len(proof["extent"])==2 and
         all(type(x) is int and x>0 for x in proof["extent"]) and
         type(proof["records"]) is list and bool(proof["records"]), "unknown typed replay receipt")
    _validate_binding(proof["binding"])
    rows=proof["records"]
    for row in rows:
        _validate_record(row)
    need([row["slot"] for row in rows]==sorted({r["slot"] for r in rows})
         and len({(r["owner"],r["ordinal"]) for r in rows})==len(rows)
         and len({r["resource"] for r in rows})==len(rows),
         "duplicate or unordered typed ownership or slot")
    return proof


DEMAND_FIELDS={"authority","binding","source","extent","sampled","typed","common"}


def prepare_join(*, authority, binding, film, extent, selected, typed, expires, common=None):
    """Seal explicit source demand (even if empty) inside the owned command."""
    need(time.monotonic()<expires,"deadline expired before independent source projection")
    actual, programs = [], {}
    for owner,occurrences,local,code,row in selected:
        key=code.hlsl_sha256,code.entry_point,code.target,code.family,tuple(code.thread_group)
        actual.append({"slot":row.shader_id,"local_slot":local,"root":row.root_signature_id,
                       "expected_program":programs.setdefault(key,len(programs)),
                       "entry":code.entry_point,"family":code.family,"target":code.target,"group":list(code.thread_group),
                       "table":owner,"occurrences":occurrences,"hlsl_sha256":code.hlsl_sha256,
                       "windows_dxil_sha256":_sha(row.blob)})
    answer={"authority":authority,"binding":binding,"source":film.digest,"extent":list(extent),"sampled":actual,
            "typed":[project_record(r,{}) for r in sorted(typed,key=lambda r:r.shader.shader_id)],
            "common":{} if common is None else common}
    need(time.monotonic()<expires,"deadline expired during independent source projection")
    return answer


def check_prepared(prepared,authority,extent):
    need(type(prepared) is dict and set(prepared)==DEMAND_FIELDS and prepared["authority"]==authority
         and prepared["extent"]==list(extent) and type(prepared["source"]) is str and
         prepared["source"].startswith("sha256:v1:") and _matches(_HEX64,prepared["source"][10:]) and
         type(prepared["sampled"]) is list and type(prepared["typed"]) is list and
         type(prepared["common"]) is dict and prepared["common"].keys() <= _COMMON_FORMATS.keys(),
         "missing or foreign sealed source demand")
    if prepared["binding"] is not None:
        _validate_binding(prepared["binding"])
        need(all(prepared["binding"].get(k)==v for k,v in authority.items()),"foreign typed binding in demand")
    else:
        need(not prepared["typed"],"typed source demand has no binding")
    return prepared


def join_prepared(roles,prepared,*,expires):
    """Check all roles against the bounded, positively retired input projection."""
    need(time.monotonic()<expires,"deadline expired before parent slot join")
    need(type(prepared) is dict and set(prepared)==DEMAND_FIELDS,"missing sealed source demand")
    expected=prepared["sampled"]
    typed=prepared["typed"]
    common=prepared["common"]
    wanted=set(common)
    if typed: wanted.add(ROLE)
    if expected: wanted.add(SAMPLED)
    need(type(roles) is dict and roles.keys()==wanted,"missing or unexpected independently demanded role")
    proof=roles.get(ROLE)
    sampled=roles.get(SAMPLED)
    peers={}
    if expected:
        need(type(sampled) is dict and set(sampled)=={"source","extent","records","metrics","seconds"}
             and sampled["source"]==prepared["source"] and sampled["extent"]==prepared["extent"]
             and _seconds(sampled["seconds"]) and type(sampled["records"]) is list and len(sampled["records"])==len(expected)
             and type(sampled["metrics"]) is dict and all(type(sampled["metrics"].get(k)) is int for k in
                ("distinct_compiles","matched_slots")) and
             sampled["metrics"]["distinct_compiles"]==len({r["expected_program"] for r in expected}) and
             sampled["metrics"]["matched_slots"]==len(expected),"missing selected parent comparison ledger")
        for demand,observed in zip(expected,sampled["records"],strict=True):
            slot=demand["slot"]
            need(type(observed) is dict and set(observed)==demand.keys() | _CODE_HASHES
                 and all(observed[k]==v for k,v in demand.items()) and
                 all(_matches(_HEX64,observed.get(k)) for k in _CODE_HASHES) and slot not in peers,
                 "missing or changed source-selected actual slot")
            peers[slot]=observed
    if typed:
        need(validate_receipt(proof)["binding"]==prepared["binding"] and proof["source"]==prepared["source"]
             and proof["extent"]==prepared["extent"],"typed replay source, extent or sealed delivery differs")
        need(proof["records"]==[{**r,**{k:peers[r["slot"]][k] for k in _CODE_HASHES}}
                                for r in typed],"typed receipt differs from independent source/slot custody")
    for role,demand in common.items():
        found=validate_common_envelope(role,roles[role])
        need(found["source_digest"]==prepared["source"] and found["extent"]==prepared["extent"]
             and all(found["metrics"].get(k)==v for k,v in demand["metrics"].items())
             and ("reused_slots" in found["metrics"])==("reused_slots" in demand["metrics"])
             and all(type(found.get(k)) is int and found[k]==demand[k] for k in demand if k.startswith("primary_"))
             and len(found["programs"])==len(demand["programs"])
             and all({k:v for k,v in actual.items() if k not in _CODE_HASHES}==wanted
                     for actual,wanted in zip(found["programs"],demand["programs"],strict=True)),
             "Common authored role, metrics or actual shader digest differs")
    need(time.monotonic()<expires,"deadline expired during parent slot join")
