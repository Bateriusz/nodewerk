"""Closed linked RDL12 replay authority and receipt joins (no exporter switches)."""
from dataclasses import dataclass
from hashlib import sha256
import json
import re
import time

ROLE = "retained_rdl12_tables_programs_v1"
FORMAT = "nodewerk.retained-rdl12-table-program-replay"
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


def bind_current(checked, *, target, profile, receipt_raw, graph_raw, package_raw, pe_raw, manifest_raw):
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
    return verified


@dataclass(frozen=True)
class _HistoricalReadOnly:
    # Not accepted as evidence by the current producer; check members on replay.
    origin: tuple


def admit_historical_archive(authenticated_origin, zip_bytes):
    """Read-only exception for exactly the original approved FHD archive."""
    keys=_KEYS | {"verifier_job"}
    need(type(authenticated_origin) is dict and set(authenticated_origin)==keys
         and all(authenticated_origin[k]==_HISTORIC[k] for k in keys)
         and type(zip_bytes) is bytes and len(zip_bytes)==7425584
         and _sha(zip_bytes)==_HISTORIC["artifact"]["sha256"],
         "not the separately authenticated historical run/attempt/artifact")
    return _HistoricalReadOnly(tuple((k,authenticated_origin[k]) for k in sorted(keys-{"artifact"})))


def historical_member_check(epoch, *, target, profile, receipt_raw, graph_raw, package_raw, pe_raw, manifest_raw):
    need(type(epoch) is _HistoricalReadOnly and dict(epoch.origin)=={
             k:_HISTORIC[k] for k in (_KEYS | {"verifier_job"})-{"artifact"}}
         and (target,profile)==(_HISTORIC["target"],_HISTORIC["profile"])
         and all(_sha(raw)==_HISTORIC[k] for k,raw in (
             ("receipt_sha256",receipt_raw),("graph_sha256",graph_raw),("package_sha256",package_raw),
             ("pe_sha256",pe_raw),("manifest_sha256",manifest_raw))),
         "historical original profile or sealed bytes differ")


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


def prepare_join(*, binding, film, extent, selected, typed, expires):
    """Seal independent source/membership facts in the owned prepare command."""
    need(time.monotonic()<expires,"deadline expired before independent source projection")
    actual, programs = [], {}
    for owner,occurrences,local,code,row in selected:
        key=code.hlsl_sha256,code.entry_point,code.target,code.family,tuple(code.thread_group)
        actual.append({"slot":row.shader_id,"local_slot":local,"root":row.root_signature_id,
                       "expected_program":programs.setdefault(key,len(programs)),
                       "entry":code.entry_point,"family":code.family,"target":code.target,"group":list(code.thread_group),
                       "table":owner,"occurrences":occurrences,"hlsl_sha256":code.hlsl_sha256,
                       "windows_dxil_sha256":_sha(row.blob)})
    answer={"binding":binding,"source":film.digest,"extent":list(extent),"sampled":actual,
            "typed":[project_record(r,{}) for r in sorted(typed,key=lambda r:r.shader.shader_id)]}
    need(time.monotonic()<expires,"deadline expired during independent source projection")
    return answer


def join_prepared(proof, sampled, prepared, *, expires):
    """Join only the bounded projection from a positively retired demand worker."""
    need(time.monotonic()<expires,"deadline expired before parent slot join")
    typed=prepared["typed"]
    need(bool(typed)==(proof is not None), "missing or unexpected typed replay")
    if not typed:
        return
    need(validate_receipt(proof)["binding"]==prepared["binding"] and proof["source"]==prepared["source"]
         and proof["extent"]==prepared["extent"],"typed replay source, extent or sealed delivery differs")
    expected=prepared["sampled"]
    need(type(sampled) is dict and set(sampled)=={"source","extent","records","metrics","seconds"}
         and sampled["source"]==prepared["source"] and sampled["extent"]==prepared["extent"]
         and type(sampled["records"]) is list and len(sampled["records"])==len(expected)
         and type(sampled["metrics"]) is dict and all(type(sampled["metrics"].get(k)) is int for k in
            ("distinct_compiles","matched_slots"))
         and sampled["metrics"]["distinct_compiles"]==len({r["expected_program"] for r in expected})
         and sampled["metrics"]["matched_slots"]==len(expected),
         "missing selected parent comparison ledger")
    peers={}
    for demand,observed in zip(expected,sampled["records"],strict=True):
        slot=demand["slot"]
        need(type(observed) is dict and all(observed.get(k)==v for k,v in demand.items()) and
             all(_matches(_HEX64,observed.get(k)) for k in ("linux_dxil_sha256","canonical_ir_sha256"))
             and slot not in peers,"missing or changed source-selected actual slot")
        peers[slot]=observed
    need(proof["records"]==[{**r,**{k:peers[r["slot"]][k] for k in ("linux_dxil_sha256","canonical_ir_sha256")}}
                            for r in typed],"typed receipt differs from independent source/slot custody")
    need(time.monotonic()<expires,"deadline expired during parent slot join")


def join_receipt(proof, sampled, *, binding, film, extent, selected, typed, expires):
    prepared=prepare_join(binding=binding,film=film,extent=extent,selected=selected,typed=typed,expires=expires)
    join_prepared(proof,sampled,prepared,expires=expires)
