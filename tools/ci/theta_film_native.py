"""Five full-resolution comparisons at the two real Theta cuts and an interior tick."""
from functools import lru_cache
import hashlib
from pathlib import Path
import struct
import time

import bunt_film_native as native
import joint_material_native as reader
import release_samples as rs

SLUG="theta"
ROLE="theta-wormhole-direct-linked-rgba.v1"
PROOF_FILE="theta-splice-native.zip"
FRAME_COUNT=10
SOURCE_FILES={"generation11":"generation11.nwgraph","wormhole":"wormhole.nwgraph"}
DIRECT={"generation11":(333913,834783),"wormhole":(0,146086,500868)}
PAIRS=((333913,"generation11",333913),(333914,"wormhole",0),(480000,"wormhole",146086),
       (834782,"wormhole",500868),(834783,"generation11",834783))
STILLS={"480000":"stills/theta-480000.png"}
EXTENT=(native.WIDTH,native.HEIGHT)
ENTRY_OVERLAY="flash_opening_release"
HELPER=rs.THETA_NATIVE_HELPER


def need(condition,message):
    if not condition:
        raise ValueError("Theta splice: "+message)


def proof():
    return native.RasterFilmProof(SLUG,ROLE,PROOF_FILE,SOURCE_FILES,STILLS,FRAME_COUNT,collect,check_capture)


def trust(root,revision):
    native.require_trusted_helper(root,revision)
    path=root/HELPER
    need(path.is_file() and not path.is_symlink() and Path(__file__).resolve()==path.resolve() and
         path.read_bytes()==rs.git(root,"show",revision+":"+HELPER),"unexpected capture helper")


def check_sources(film):
    """The first raster sample is the sole selected sample with a master overlay."""
    import nw20_composition
    need((film.width,film.height)==EXTENT,"wrong master extent")
    for tick,role,local in PAIRS:
        active=[c for c in film.clips if c.start<=tick<c.end]
        need(len(active)==1 and active[0].target==SOURCE_FILES[role] and
             tick-active[0].start+active[0].local_start==local,"wrong source cue or local tick")
        titles=[t for t in film.titles if t.start<=tick<t.end]
        if tick==333914:
            need(len(titles)==1,"entry must contain exactly the existing white overlay")
            t=titles[0]
            need((t.node,t.start,t.end,t.fade_in,t.fade_out,t.asset["id"])==(ENTRY_OVERLAY,333914,417392,0,0,"uniform_screen_white"),
                 "entry overlay, alpha or timing changed")
            rect,mask=nw20_composition.title_output_pixels(t,EXTENT)
            need(rect==(0,0,*EXTENT) and mask==b"\xff"*(EXTENT[0]*EXTENT[1]),"entry overlay must cover every pixel")
        else:
            need(not titles,"unexpected overlay at comparison tick")
    first=film.clips[:3]
    need(tuple((c.start,c.end,c.local_start) for c in first)==((0,333914,0),(333914,834783,0),(834783,1001740,834783))
         and first[0].graph==first[2].graph,"cut or repeated neighbor differs")
    return {role:hashlib.sha256(next(c.graph for c in first if c.target==name).encode()).hexdigest()
            for role,name in SOURCE_FILES.items()}


def _row(color):
    return struct.pack("<4f",color,color,color,1)*EXTENT[0]


@lru_cache(maxsize=2)
def uniform_hash(color):
    digest=hashlib.sha256()
    row=_row(color)
    for _ in range(EXTENT[1]):
        digest.update(row)
    return digest.hexdigest()


def collect(observer,packages,work,stills,receipt):
    need(not receipt and set(packages)=={*DIRECT,"mixed"},"wrong package or initial receipt")
    receipt.update(sessions=[],comparisons=[],stills={},frames_submitted=0,frames_captured=0)
    stills.mkdir()
    baseline={}
    for role,ticks in DIRECT.items():
        def direct(tick,path,elapsed,stats):
            start=time.monotonic_ns()
            data=native.scan_frame(path)
            if role=="generation11" and tick==333913:
                need(data["nonblack_pixels"]>0,"first Generation 11 frame is empty")
                receipt["eligibility"]={"tick":tick,"reader_sha256":native.filehash(observer),
                     "package_sha256":native.filehash(packages[role]),"checked_before_next_render":True,
                     "elapsed_ms":elapsed+(time.monotonic_ns()-start)//1000000,"stats":stats,**data}
            if role=="wormhole" and tick==0:
                need(data["sha256"]==uniform_hash(0),"zero-scale direct entry must be opaque black")
                # check_sources authenticated the full-coverage white row and its
                # exact alpha at this integer tick. Apply it only to this baseline.
                with path.open("wb") as stream:
                    row=_row(1)
                    for _ in range(EXTENT[1]):
                        stream.write(row)
            if role=="wormhole" and tick==146086:
                need(data["nonblack_pixels"]>0,"interior raster frame is empty")
                receipt["stills"]["480000"]=native.derive_png(path,stills/Path(STILLS["480000"]).name)
            baseline[role,tick]=path
            return data
        native._capture_session(observer,packages[role],ticks,work/role,receipt,direct,frame_limit=FRAME_COUNT)
    mapping={t:(role,local) for t,role,local in PAIRS}
    def linked(tick,path,elapsed,stats):
        role,local=mapping[tick]
        comparison=baseline[role,local]
        receipt["first_pending"]=(path,comparison)
        data=native.scan_frame(path,baseline=comparison)
        receipt["comparisons"].append({"tick":tick,"direct":[role,local],"overlay":ENTRY_OVERLAY if tick==333914 else None,
                                       "bytes_compared":native.FRAME_BYTES,"sha256":data["sha256"]})
        path.unlink()
        return data
    native._capture_session(observer,packages["mixed"],tuple(mapping),work/"mixed",receipt,linked,frame_limit=FRAME_COUNT)
    need(receipt["frames_submitted"]==receipt["frames_captured"]==FRAME_COUNT,"incomplete native observations")


def check_capture(body,hashes,reader_sha):
    fields={"sessions","comparisons","stills","frames_submitted","frames_captured","eligibility","adapter"}
    need(type(body) is dict and set(body)==fields and set(hashes)=={*DIRECT,"mixed"},"invalid capture receipt")
    need(type(body["frames_submitted"]) is int and type(body["frames_captured"]) is int and
         body["frames_submitted"]==body["frames_captured"]==FRAME_COUNT,"wrong frame count")
    rows={}
    sequence=(*DIRECT.items(),("mixed",tuple(t for t,_,_ in PAIRS)))
    need(len(body["sessions"])==len(sequence),"wrong session inventory")
    for (role,ticks),session in zip(sequence,body["sessions"],strict=True):
        need(type(session) is dict and set(session)=={"captures","events","stats","package_sha256","elapsed_ms"} and
             session["package_sha256"]==hashes[role] and reader._integer(session["elapsed_ms"],0,(native.SESSION_SECONDS+30)*1000),
             "invalid source, package or session timing")
        adapter=reader._events(session["events"],session["stats"],ticks,hashes[role])
        need(native.exact(adapter,body["adapter"]),"adapter changed between sessions")
        need(len(ticks)==len(session["captures"]),"incomplete session")
        for tick,row in zip(ticks,session["captures"],strict=True):
            need(type(row) is dict and set(row)=={"tick","bytes","sha256","finite_opaque_pixels","nonblack_pixels"} and
                 all(type(row[k]) is int for k in ("tick","bytes","finite_opaque_pixels","nonblack_pixels")) and
                 row["tick"]==tick and row["bytes"]==native.FRAME_BYTES and row["finite_opaque_pixels"]==EXTENT[0]*EXTENT[1] and
                 reader._integer(row["nonblack_pixels"],0,row["finite_opaque_pixels"]) and reader._sha(row["sha256"]),
                 "invalid whole-frame readback")
            rows[role,tick]=row
    first=rows["generation11",333913]
    eligibility=body["eligibility"]
    need(first["nonblack_pixels"]>0 and type(eligibility) is dict and
         reader._integer(eligibility.get("elapsed_ms"),0,native.SESSION_SECONDS*1000),"missing first-frame eligibility")
    need(native.exact(eligibility,{**first,"reader_sha256":reader_sha,"package_sha256":hashes["generation11"],
         "checked_before_next_render":True,"elapsed_ms":eligibility["elapsed_ms"],
         "stats":{**body["adapter"],"adapter_identity_queried":True,"fence_retired":True,"package_sha256":hashes["generation11"],
                  "session_renders":1,"width":EXTENT[0],"height":EXTENT[1]}}),"first admission does not bind this reader and source")
    comparisons=[]
    for tick,role,local in PAIRS:
        direct=rows[role,local]
        linked=rows["mixed",tick]
        overlay=tick==333914
        if overlay:
            need(direct["nonblack_pixels"]==0 and direct["sha256"]==uniform_hash(0) and
                 linked["nonblack_pixels"]==EXTENT[0]*EXTENT[1] and linked["sha256"]==uniform_hash(1),
                 "entry direct or applied master overlay differs")
        else:
            need(linked["sha256"]==direct["sha256"] and linked["nonblack_pixels"]==direct["nonblack_pixels"],
                 "direct and linked whole-frame readings differ")
        comparisons.append({"tick":tick,"direct":[role,local],"overlay":ENTRY_OVERLAY if overlay else None,
                            "bytes_compared":native.FRAME_BYTES,"sha256":linked["sha256"]})
    need(native.exact(body["comparisons"],comparisons) and rows["wormhole",146086]["nonblack_pixels"]>0,
         "wrong ordered comparisons or missing raster interior")
    need(type(body["stills"]) is dict and set(body["stills"])==set(STILLS),"missing raster interior still")
    still=body["stills"]["480000"]
    need(type(still) is dict and set(still)=={"bytes","sha256","conversion"} and
         reader._integer(still["bytes"],1,EXTENT[0]*EXTENT[1]*3+100000) and reader._sha(still["sha256"]) and
         still["conversion"]=="RGBA32F RGB clamped to [0,1], rounded to RGB8; lossless PNG","invalid interior still")
    return {"frames":FRAME_COUNT,"direct_linked_comparisons":len(PAIRS),"bytes_compared":native.FRAME_BYTES*len(PAIRS),
            "adapter":body["adapter"],"session_ms":[s["elapsed_ms"] for s in body["sessions"]]}
