"""NW-54 candidate execution: parent-plan-bound sharding and exact union.

Not an Actions authorization or a replacement for the stock gate. The caller
must independently authenticate each producer/output/archive before passing
its local directory. Do not run these commands against historical delivery.
"""
from __future__ import annotations

import argparse
import lzma
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import struct
import subprocess
import tempfile
import time
from zipfile import BadZipFile
import zlib

from windows_parallel_topology import partition, AFFINITY
from native_build_limits import validate_dimensions

MANIFEST = "nw54-shard.json"
SCHEMA = "nodewerk.nw54.shard.v2"
CONFIG_SCHEMA = "nodewerk.nw54.execution.v2"
AGGREGATE = "nodewerk.nw54.aggregate.v2"
PEER_RESULTS = {"success", "failure", "cancelled", "skipped"}
DATA_ERRORS = (ValueError, KeyError, TypeError, OSError, BadZipFile, NotImplementedError,
               zlib.error, lzma.LZMAError, EOFError, struct.error, subprocess.SubprocessError)
VARIANT = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
NUM = re.compile(r"[1-9][0-9]{0,19}")
SHA = re.compile(r"[0-9a-f]{40}")
HASH = re.compile(r"[0-9a-f]{64}")
ROLES = ("native", "samples")


def need(ok, problem):
    if not ok:
        raise ValueError(problem)


def matches(regex, value):
    return isinstance(value, str) and regex.fullmatch(value) is not None


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def read(path):
    def pairs(items):
        result = dict(items)
        need(len(result) == len(items), "duplicate JSON key")
        return result
    try:
        def invalid_constant(value):
            raise ValueError("nonfinite JSON value")
        return json.loads(path.read_bytes(), object_pairs_hook=pairs, parse_constant=invalid_constant)
    except RecursionError as exc:
        raise ValueError("invalid JSON nesting") from exc


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def regular(path):
    return isinstance(path, Path) and path.is_file() and not path.is_symlink() and not getattr(path, "is_junction", lambda:False)()


def directory(path):
    return path.is_dir() and not path.is_symlink() and not getattr(path, "is_junction", lambda:False)()


def inventory(root):
    need(directory(root) and root.resolve() == root.absolute(), "unsafe shard root")
    result = {}
    folded = set()
    for path in sorted(root.rglob("*")):
        need(not path.is_symlink() and not getattr(path, "is_junction", lambda:False)(),
             "linked shard member")
        rel = path.relative_to(root).as_posix()
        need(rel.casefold() not in folded and not any(
             not re.fullmatch(r"[a-zA-Z0-9._-]+", part) or part in (".","..") or part.endswith(".")
             or re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?",part,re.I)
             for part in PurePosixPath(rel).parts), "unsafe or aliased shard member")
        folded.add(rel.casefold())
        if directory(path):
            continue
        need(regular(path), "non-regular shard member")
        if rel != MANIFEST:
            result[rel] = file_hash(path)
    need(bool(result), "empty shard payload")
    return result


def configuration(plan, variant, native_shards, sample_shards, outer, ninja, *, head):
    """Derive exact work from the full plan; do not rewrite its id or authority."""
    need(matches(VARIANT, variant) and variant != "stock", "invalid variant")
    need(plan["delivery"] == "none" and plan["event"] in ("pull_request","workflow_dispatch")
         and not plan.get("docs_only") and not plan.get("routing_error")
         and not plan["jobs"].get("windows-nw23-proof")
         and plan["jobs"].get("windows-python-harness-a") is True
         and plan["jobs"].get("windows-native-raster-base") is True
         and all(plan["jobs"].get(name) is True for name in
                 ("windows-production","windows-authoring","windows-release-samples","windows-native-proofs"))
         and plan["groups"].get("native") is True,
         "unsupported source route: retain stock workflow")
    need(matches(SHA,plan["revision"]) and matches(SHA,plan["tree"]) and matches(HASH,plan["id"])
         and matches(SHA,head), "invalid parent identity")
    if plan["event"] == "pull_request":
        need(matches(SHA,plan.get("base")) and head != plan["base"],
             "missing independent PR head/base")
    else:
        need(plan.get("base") is None and head == plan["revision"], "wrong dispatch identity")
    validate_dimensions(outer, ninja)
    native = partition([x["id"] for x in plan["targets"]], native_shards)
    samples = partition(list(plan["release_samples"]), sample_shards, AFFINITY)
    # Do not advertise a saturated worker-factor contrast for mixed-cap rows.
    return dict(schema=CONFIG_SCHEMA, variant=variant, source=plan["revision"], tree=plan["tree"],
                plan=plan["id"], head=head, base=plan.get("base"),
                native=native["shards"], samples=samples["shards"],
                requested=dict(native=native_shards,samples=sample_shards,outer=outer,ninja=ninja),
                saturated_native=all(len(s)>=outer for s in native["shards"]),
                native_work_caps=[min(outer,len(s)) for s in native["shards"]],
                admitted_native=None, observed_occupied_workers=None,
                sample_outer=1, execution_authorized=False)


def checked_config(plan, config):
    need(type(config) is dict and type(config.get("requested")) is dict,"invalid configuration")
    r=config["requested"]
    expected=configuration(plan,config["variant"],r["native"],r["samples"],r["outer"],r["ninja"],head=config["head"])
    need(canonical(config)==canonical(expected),"configuration differs from full plan")
    return expected


def shard_view(plan, config, role, index):
    config=checked_config(plan,config)
    need(role in ROLES and type(index) is int and 0<=index<len(config[role]),"invalid shard index")
    units=config[role][index]
    result=deepcopy(plan)
    if role=="native":
        result["targets"]=[t for t in plan["targets"] if t["id"] in units]
        need(len(result["targets"])==len(units),"wrong native view")
    else:
        result["release_samples"]={k:v for k,v in plan["release_samples"].items() if k in units}
        need(len(result["release_samples"])==len(units),"wrong sample view")
    # Only for direct function calls AFTER full parent check; never pass the
    # reduced view to product_plan.check or publish it as an authenticated plan.
    return result


def checked_source(plan, config):
    """Use the independent stock event/checkout check, not a caller's head."""
    from product_plan import check, facts
    check(plan)
    value = checked_config(plan,config)
    event, revision, _event_base, head, _profile = facts()
    need(event == plan["event"] and revision == plan["revision"] and
         value["head"] == (head if event == "pull_request" else revision),
         "configuration differs from independently observed event head")
    return value


def common_scope(plan, config, role):
    need(role in ROLES, "invalid aggregate role")
    config = checked_config(plan,config)
    run,attempt=(os.environ.get(k,"") for k in ("GITHUB_RUN_ID","GITHUB_RUN_ATTEMPT"))
    need(matches(NUM,run) and matches(NUM,attempt),"missing exact attempt")
    return dict(configuration=digest(config),variant=config["variant"],source=plan["revision"],
                head=config["head"],base=config["base"],tree=plan["tree"],plan=plan["id"],
                run=run,attempt=attempt,role=role)


def shared_inputs(role, value):
    """Expected input identity is separate from the shard's own manifest."""
    need(role in ROLES and type(value) is dict and
         set(value)=={"toolchain_sha256","dxc_sha256","template"} and
         all(matches(HASH,value[k]) for k in ("toolchain_sha256","dxc_sha256")),
         "invalid independently bound toolchain input")
    template=value["template"]
    if role=="native":
        need(type(template) is dict and set(template)=={"payload_sha256","executable_sha256","signature_sha256"}
             and all(matches(HASH,v) for v in template.values()),"invalid independently bound release template")
    else:
        need(template is None,"sample shard must not claim shared release template")
    return deepcopy(value)


def scope(plan, config, role, index, shared):
    view=shard_view(plan,config,role,index)
    return dict(schema=SCHEMA,**common_scope(plan,config,role),shard=index,
                units=config[role][index],
                inputs=digest(view["targets"] if role=="native" else view["release_samples"]),
                shared=shared_inputs(role,shared))


def seal(root, plan, config, role, index, shared):
    record=dict(scope=scope(plan,config,role,index,shared),files=inventory(root))
    with (root/MANIFEST).open("x",encoding="utf-8") as out:
        json.dump(record,out,sort_keys=True,indent=2)
        out.write("\n")
    return digest(record)


def verify_shard(root, plan, config, role, index, expected, shared):
    need(matches(HASH,expected),"missing independently authenticated payload digest")
    record=dict(scope=scope(plan,config,role,index,shared),files=inventory(root))
    need(regular(root/MANIFEST) and canonical(read(root/MANIFEST))==canonical(record)
         and digest(record)==expected,"stale, foreign or altered shard")
    return record


def observe_inputs(plan, config, role, repo, dxc, template, template_payload, expected):
    """Check actual local inputs against the separately bound expected identity.

    This does not authenticate the Actions producer; local callers must have
    already verified custody of the release-template payload. No cache or
    caller-provided digest can stand in for the actual bytes.
    """
    from payload import bind
    expected=shared_inputs(role,expected)
    need(regular(dxc),"missing real local DXC")
    if role=="native":
        import release_inputs
        need(regular(template) and isinstance(template_payload,Path) and directory(template_payload),
             "missing local template or authenticated release payload")
        record=bind(template_payload,plan,"release-template")
        need(regular(template_payload/"ci-payload.json") and read(template_payload/"ci-payload.json")==record,
             "release-template manifest mismatch")
        signature=template_payload/"release-signature.json"
        # The local build directory contains the imported template at the exact
        # stock relative path. Compare local configuration and actual tool files.
        member=Path(release_inputs.MEMBERS[0])
        build=template
        for _ in member.parts:
            build=build.parent
        need(template==build/member and file_hash(template)==file_hash(template_payload/member),
             "local release template differs from authenticated producer")
        local=release_inputs.configuration(build)
        need(local==read(signature) and local["tools"]["NW_DXC_EXECUTABLE"]==file_hash(dxc),
             "local release configuration/DXC differs from producer")
        observed=dict(toolchain_sha256=digest(local),dxc_sha256=file_hash(dxc),
                      template=dict(payload_sha256=digest(record),executable_sha256=file_hash(template),
                                    signature_sha256=file_hash(signature)))
    else:
        import release_sample_delivery as samples
        # The sample build owns a different local configuration. Bind its stock
        # source/toolchain closure and real local executable identities, without
        # claiming the MSVC release-template is usable for film linking.
        cfg=samples.toolchain(repo,config["head"])
        need(cfg==samples.toolchain(repo,plan["revision"]),"sample head/merge toolchain differs")
        tools={}
        for name in ("cl.exe","link.exe","cmake.exe","ninja.exe"):
            resolved=shutil.which(name)
            need(resolved is not None and regular(Path(resolved)),"missing pinned sample tool: "+name)
            tools[name]=file_hash(Path(resolved))
        observed=dict(toolchain_sha256=digest(dict(stock=cfg,tools=tools)),
                      dxc_sha256=file_hash(dxc),template=None)
    need(observed==expected,"actual local build inputs differ from expected shard identity")
    return observed


def build_shard(plan, config, role, index, repo, output, dxc, template=None, *,
                shared, template_payload=None):
    config=checked_source(plan,config)
    view=shard_view(plan,config,role,index)
    # R1 resource review is explicitly a fixture, not real launch authority.
    # This boundary must not be used by a hosted workflow until the real
    # collector and complete-cohort admission have been reviewed.
    need(os.environ.get("GITHUB_ACTIONS")!="true","NW54 hosted measurement remains HOLD")
    need(os.name=="nt" and regular(dxc),"requires pinned real Windows tools")
    need(not output.exists() and not output.is_symlink(),"output must be fresh")
    shared=observe_inputs(plan,config,role,repo,dxc,template,template_payload,shared)
    started=time.monotonic()
    print("NW54 START",role,index,config[role][index],flush=True)
    if role=="native":
        import native_production as native
        stock=repo/"build/current-production"
        need(regular(template) and not stock.exists() and not stock.is_symlink() and
             output != stock and stock not in output.parents, "fresh native build and verified template required")
        need(output.parent.is_dir(),"missing output parent")
        p=config["requested"]
        validate_dimensions(p["outer"],p["ninja"])
        print("NW54 requested policy",p["outer"],p["ninja"],"work cap",
              config["native_work_caps"][index],
              "actual admission/occupancy must be recorded by the producer; no hosted claim",flush=True)
        native.build_native_set(repo,view,template,dxc,plan["revision"],
                                requested_workers=str(p["outer"]),requested_jobs=str(p["ninja"]),
                                build_only=True)
        stock.rename(output)
    else:
        import release_sample_delivery as samples
        samples.run("preflight",view,repo,output)
        samples.run("build",view,repo,output,dxc)
    observe_inputs(plan,config,role,repo,dxc,template,template_payload,shared)
    result=seal(output,plan,config,role,index,shared)
    print("NW54 END",role,index,round(time.monotonic()-started,6),result,flush=True)
    return result


def expected_samples(view):
    import release_samples as rs
    targets=view["release_samples"]
    names={slug+"-fhd.zip" for slug in targets}
    if rs.JOINT_FIXTURE in targets:
        names.add(rs.JOINT_FIXTURE+"-native.zip")
    for slug in (rs.BUNT_FIXTURE,"theta"):
        if slug in targets:
            import bunt_film_native as bunt
            names.add(bunt.proof_for(slug).archive)
    return names


def expected_site(config,role,index):
    # Deterministic local analogue of the R1 fixed-site producer-link
    # fixture. Actual static Actions output provenance is not supplied here.
    return f"{config['variant']}-{role}-{index}"


def binding_for(config,role,index,value):
    fields={"site","check_run_id","artifact_id","archive_sha256","payload_sha256"}
    need(type(value) is dict and set(value)==fields and
         value["site"]==expected_site(config,role,index) and
         all(matches(NUM,value[k]) for k in ("check_run_id","artifact_id")) and
         all(matches(HASH,value[k]) for k in ("archive_sha256","payload_sha256")),
         "invalid or foreign producer binding")
    return deepcopy(value)


def write_new_json(path,value):
    with path.open("x",encoding="utf-8") as stream:
        json.dump(value,stream,sort_keys=True,indent=2,allow_nan=False)
        stream.write("\n")


def error_type(error):
    # Avoid recording arbitrary local paths or subprocess argv in reports.
    return type(error).__name__


def copy_member(source,dest,expected):
    need(regular(source) and not dest.exists() and not dest.is_symlink(),
         "missing source or duplicate output")
    shutil.copyfile(source,dest)
    need(file_hash(dest)==expected,"copied bytes differ from verified shard")


def verify_sample_members(view, root, record, repo, details):
    """Independently verify every intact sample and its required native proof.

    Use the original verifier per sample (including its ordinary-before-native
    ordering). The observer only records successful stock checks. A missing
    joint/native proof must not prevent ordinary verification or later peers.
    """
    import release_samples as rs
    import release_sample_delivery as samples
    from payload import bind
    files=record["files"]
    expected=expected_samples(view)
    exact=set(files)==expected
    for slug,target in sorted(view["release_samples"].items()):
        result=details[slug]=dict(ordinary=False,native=None,proof=False)
        single=deepcopy(view)
        single["release_samples"]={slug:target}
        names=expected_samples(single)
        result["native"]=False if len(names)>1 else None
        def observed(name,kind):
            need(name==slug and kind in ("ordinary","native"),"unexpected stock observer event")
            result[kind]=True
        try:
            with tempfile.TemporaryDirectory(prefix="nw54-sample-") as temp:
                local=Path(temp).resolve()
                for name in sorted(names & set(files)):
                    copy_member(root/name,local/name,files[name])
                write_new_json(local/"ci-payload.json",bind(local,single,rs.ROLE))
                samples.run("verify",single,repo,local,observe=observed)
                need(result["ordinary"] is True and result["native"] is not False and names<=set(files),
                     "incomplete stock sample observation")
                result["proof"]=True
        except DATA_ERRORS as error:
            result["error"]=error_type(error)
    need(exact and all(r["proof"] for r in details.values()),
         "missing, foreign or invalid selected sample proof")


def validate_peer(row,config,role,index,aliases):
    need(type(row) is dict and set(row)=={"result","root","binding"} and
         isinstance(row["result"],str) and row["result"] in PEER_RESULTS,
         "malformed required peer")
    need(row["result"]=="success","required peer did not succeed")
    binding=binding_for(config,role,index,row["binding"])
    root=row["root"]
    need(isinstance(root,Path) and index not in aliases,"missing or aliased peer")
    return root,binding


def aliased_peers(peers,config,role):
    """All colliding identities fail, without suppressing unrelated peers."""
    seen={}
    bad=set()
    for i,row in peers.items():
        if type(i) is not int or not 0<=i<len(config[role]) or type(row) is not dict:
            continue
        try:
            binding=binding_for(config,role,i,row.get("binding"))
            root=row.get("root")
            keys=[(k,binding[k]) for k in ("check_run_id","artifact_id","archive_sha256","payload_sha256")]
            if isinstance(root,Path):
                keys.append(("root",str(root.resolve()).casefold()))
            for key in keys:
                if key in seen:
                    bad.update((i,seen[key]))
                else:
                    seen[key]=i
        except (ValueError,TypeError,OSError,RuntimeError):
            # A malformed or unresolvable local path cannot qualify; validate
            # that peer again in its own boundary. Never count it as a pass.
            bad.add(i)
    return bad


def required_observation(other_required):
    need(type(other_required) is dict and all(isinstance(k,str) and isinstance(v,str) and v in
         (PEER_RESULTS|{"missing"}) for k,v in other_required.items()),"invalid peer-job observation")
    return dict(other_required)


def envelope(plan,config,role,shared,bindings,stock_digest,other_required):
    need(type(bindings) is list and len(bindings)==len(config[role]) and matches(HASH,stock_digest),
         "missing aggregate constituents")
    ordered=[binding_for(config,role,i,value) for i,value in enumerate(bindings)]
    for key in ("check_run_id","artifact_id","archive_sha256","payload_sha256"):
        need(len({row[key] for row in ordered})==len(ordered),"duplicate aggregate constituent")
    return dict(schema=AGGREGATE,**common_scope(plan,config,role),shared=shared_inputs(role,shared),
                shards=ordered,stock_payload_sha256=stock_digest,
                other_required=required_observation(other_required))


def assemble(plan, config, role, peers, shared, output, repo, summary, *, other_required=None):
    """Retain peer evidence independently; publish only a verified exact union.

    The input bindings represent independently supplied local fixture records,
    not GitHub authority. They must ultimately be reconstructed from real
    static job outputs and exact-attempt archive custody, not user JSON.
    """
    from payload import bind
    config=checked_source(plan,config)
    shared=shared_inputs(role,shared)
    need(type(peers) is dict,"invalid peer inventory")
    need(not output.exists() and not output.is_symlink() and not summary.exists() and not summary.is_symlink(),
         "aggregate/summary output must be fresh")
    resolved_summary,resolved_output=summary.resolve(),output.resolve()
    need(resolved_summary!=resolved_output and resolved_output not in resolved_summary.parents,
         "summary must be outside the ordinary payload")
    other_required=required_observation({} if other_required is None else other_required)
    output.parent.mkdir(parents=True,exist_ok=True)
    summary.parent.mkdir(parents=True,exist_ok=True)
    report=dict(schema="nodewerk.nw54.aggregate-observation.v2",**common_scope(plan,config,role),
                shared=shared,peers={},other_required_failures={k:v for k,v in other_required.items() if v!="success"},
                unexpected_peers=any(type(i) is not int or not 0<=i<len(config[role]) for i in peers),
                complete=False,qualification=False,status="failed",aggregate=None)
    aliases=aliased_peers(peers,config,role)
    approved=[]
    try:
        with tempfile.TemporaryDirectory(dir=output.parent) as temp:
            dest=Path(temp)/"aggregate"
            dest.mkdir()
            if role=="native":
                (dest/"targets").mkdir()
                import native_production as native
            for index in range(len(config[role])):
                row=peers.get(index)
                result=report["peers"][str(index)]=dict(proof=False,units=config[role][index],
                    producer_result=(row.get("result") if type(row) is dict and
                                     isinstance(row.get("result"),str) and row["result"] in PEER_RESULTS else
                                     "missing" if index not in peers else "invalid"),stage="binding")
                try:
                    root,binding=validate_peer(row,config,role,index,aliases)
                    result["binding"]=binding
                    result["stage"]="manifest"
                    record=verify_shard(root,plan,config,role,index,binding["payload_sha256"],shared)
                    view=shard_view(plan,config,role,index)
                    result["stage"]="stock-verifier"
                    if role=="native":
                        native.verify_set(view,root,build_only=True)
                        need({p.name for p in root.iterdir()}=={"targets","production-index.json",
                             "nodewerk-player.exe","build.json",MANIFEST},"unexpected native shard members")
                    else:
                        result["samples"]={}
                        verify_sample_members(view,root,record,repo,result["samples"])
                    approved.append((index,root,binding,record,view))
                    result.update(proof=True,stage="verified")
                except DATA_ERRORS as error:
                    result["error"]=error_type(error)
            # Do not stop at an invalid first shard: the loop above visits all.
            need(not report["unexpected_peers"] and len(approved)==len(config[role]),
                 "missing, failed or invalid selected shard")
            report["stage"]="copy-and-union"
            for index,root,binding,record,view in approved:
                for name,sha in record["files"].items():
                    if role=="native" and not name.startswith("targets/"):
                        continue
                    target=dest/name
                    target.parent.mkdir(parents=True,exist_ok=True)
                    copy_member(root/name,target,sha)
            if role=="native":
                native.assemble(plan,dest)
                native.verify_set(plan,dest,build_only=True)
                payload_role="native-common"
            else:
                import release_samples as rs
                import release_sample_delivery as samples
                need({p.name for p in dest.iterdir()}==expected_samples(plan),"wrong complete sample inventory")
                payload_role=rs.ROLE
            record=bind(dest,plan,payload_role)
            write_new_json(dest/"ci-payload.json",record)
            if role=="samples":
                samples.run("verify",plan,repo,dest)
            # Recheck the copied inventory after the full verifier.
            need(bind(dest,plan,payload_role)==record,"aggregate bytes changed during verification")
            combined=envelope(plan,config,role,shared,[row[2] for row in approved],digest(record),other_required)
            need(not output.exists() and not output.is_symlink(),"aggregate destination changed")
            dest.rename(output)
            report.update(complete=True,stage="complete",aggregate=combined,
                          aggregate_sha256=digest(combined))
            need(not report["other_required_failures"],"unrelated required job did not succeed")
            report["status"]="passed"
    except DATA_ERRORS as error:
        report["error"]=error_type(error)
        raise
    finally:
        write_new_json(summary,report)
    return report["aggregate_sha256"]


def verify_aggregate(plan,config,role,shared,bindings,root,report,expected,repo,*,other_required=None):
    """Check the separate experiment identity plus the ordinary stock payload.

    Bindings must come from the independent expected-site transfer contract;
    identical stock payload bytes across variants do not establish custody.
    """
    from payload import bind
    config=checked_source(plan,config)
    other_required=required_observation({} if other_required is None else other_required)
    need(type(report) is dict and report.get("complete") is True and report.get("status")=="passed"
         and report.get("qualification") is False and report.get("other_required_failures")=={}
         and all(value=="success" for value in other_required.values()),
         "aggregate observation is not complete and successful")
    if role=="native":
        import native_production as native
        native.verify_set(plan,root,build_only=True)
        payload_role="native-common"
    else:
        import release_samples as rs
        import release_sample_delivery as samples
        samples.run("verify",plan,repo,root)
        payload_role=rs.ROLE
    record=bind(root,plan,payload_role)
    need(read(root/"ci-payload.json")==record,"ordinary aggregate payload changed")
    observed=envelope(plan,config,role,shared,bindings,digest(record),other_required)
    need(report.get("aggregate")==observed and report.get("aggregate_sha256")==expected
         and matches(HASH,expected) and digest(observed)==expected,"foreign or altered experiment aggregate")
    return observed


def main():
    from product_plan import check, facts
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("command",choices=("describe","build","assemble","verify"))
    p.add_argument("--variant")
    p.add_argument("--native-shards",type=int)
    p.add_argument("--sample-shards",type=int)
    p.add_argument("--outer",type=int,default=2)
    p.add_argument("--ninja",type=int,default=2)
    p.add_argument("--config",type=Path)
    p.add_argument("--role",choices=ROLES)
    p.add_argument("--index",type=int)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--dxc",type=Path)
    p.add_argument("--template",type=Path)
    p.add_argument("--shared",type=Path)
    p.add_argument("--template-payload",type=Path)
    p.add_argument("--peers",type=Path)
    p.add_argument("--summary",type=Path)
    p.add_argument("--other-required",type=Path)
    p.add_argument("--expected")
    a=p.parse_args()
    plan=json.loads(os.environ["PLAN"])
    check(plan)
    if a.command=="describe":
        event,revision,_base,head,_profile=facts()
        value=configuration(plan,a.variant,a.native_shards,a.sample_shards,a.outer,a.ninja,
                            head=head if event=="pull_request" else revision)
        with a.out.open("x",encoding="utf-8") as out:
            json.dump(value,out,sort_keys=True,indent=2)
        return
    config=checked_source(plan,read(a.config))
    shared=shared_inputs(a.role,read(a.shared))
    if a.command=="build":
        result=build_shard(plan,config,a.role,a.index,Path.cwd(),a.out.absolute(),a.dxc,a.template,
                           shared=shared,template_payload=a.template_payload)
    else:
        need(a.peers is not None and a.summary is not None,"peer bindings and summary required")
        raw=read(a.peers)
        need(type(raw) is dict and all(re.fullmatch(r"0|[1-9][0-9]*",k) for k in raw),
             "invalid indexed peer input")
        peers={int(k):({**v,"root":Path(v["root"])} if type(v) is dict and isinstance(v.get("root"),str)
                       else v) for k,v in raw.items()}
        other=required_observation(read(a.other_required) if a.other_required else {})
        if a.command=="assemble":
            result=assemble(plan,config,a.role,peers,shared,a.out.absolute(),Path.cwd(),a.summary.absolute(),
                            other_required=other)
        else:
            need(set(peers)==set(range(len(config[a.role]))),"wrong independent verifier peer inventory")
            aliases=aliased_peers(peers,config,a.role)
            bindings=[validate_peer(peers[i],config,a.role,i,aliases)[1] for i in range(len(peers))]
            verify_aggregate(plan,config,a.role,shared,bindings,a.out.absolute(),read(a.summary),a.expected,
                             Path.cwd(),other_required=other)
            result=a.expected
    print("NW54 payload digest:",result,flush=True)
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"],"a") as out:
            print("digest="+result,file=out)


if __name__=="__main__":
    main()
