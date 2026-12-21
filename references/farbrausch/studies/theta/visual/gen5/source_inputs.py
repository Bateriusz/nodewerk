"""Rebuild/check the Gen5 static border input; never synthesize its target."""

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[5]
sys.path.insert(0, str(REPO / "tools"))
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_image_program as texture

PIN = "abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48"
ASSET = HERE / "bwrect.image.json"
# Source operator IDs indexed into the pinned project, not nodewerk graph IDs.
OPERATORS = {
    346:(42692,0x21),351:(43472,0x39),353:(43672,0x39),357:(44324,0x2c),359:(44500,0x02),
    707:(89288,0x96),715:(90392,0xa6),716:(90456,0x86),717:(90544,0x96),718:(90624,0xc1),
    720:(91716,0xc3),721:(92332,0xeb),722:(92400,0x01),723:(92480,0xf0),
    724:(93664,0x06),725:(93740,0xea),727:(93872,0x06),729:(94020,0x26),730:(94096,0x26),
    731:(94172,0xd0),732:(94544,0xd0),979:(121996,0xf0),982:(124196,0xe6),
    983:(124268,0xeb),987:(124592,0xeb),991:(124940,0x06),996:(125380,0x02),
}
# Optional immutable-byte check of the cited C++ branch, separate from the
# editable project hash. Paths are relative to the original werkkzeug3 root.
PLAYER = {
    "player_demo/demo_config.hpp": "9a36944c890f5ce645010bb16a7db406fbcc3d7b14ffac4f5a620ef737aa8f96",
    "genoverlay.hpp": "c4063b209ddc474614d5d14e4a8af4fa75099c3d4853822ff4c2d6747dc4d03e",
    "genoverlay.cpp": "581a78b07966c298821f5f250849c737aec5d111430172cf3d0efc500ceaba77",
    "genmesh.cpp": "edcb46345c6ddb4baee19ee0b7703ad463e3896a6d7423119f80e45cff6b0dbd",
    "genmaterial.cpp": "dc936083e6a0f9c6a3082ea2d00e20a5967a11162e61e23c6511f3631874daa5",
    "materials/material11.hpp": "f3d64a5ec874739c2b8368661892355183859f3766974a9302f792b5b3ff8365",
    "materials/material11.psh": "6434a22e8f6c7d9328909692abd8dd4e73efbd4f75f052079db891e733e98edf",
    "kdoc.cpp": "753909ae33e15cf1065bdc5496c5a202e53d0d64722a1b11f63bc9351938a30f",
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def string(raw, offset):
    n, = struct.unpack_from("<I",raw,offset)
    return raw[offset+4:offset+4+n].decode("latin-1"),offset+4+((n+3)&~3)


def floats(words):
    return struct.unpack(f"<{len(words)}f",struct.pack(f"<{len(words)}I",*words))


@dataclass(frozen=True)
class Owner:
    name: str
    links: tuple
    words: tuple
    page: int
    x: int
    y: int
    width: int


def read_owners(raw):
    owners={}
    for i,(p,opcode) in OPERATORS.items():
        h=struct.unpack_from("<13I",raw,p)
        require(h[0]==opcode and not h[8], f"unexpected operator class/bypass at {i}")
        name,p=string(raw,p+52)
        links=[]
        for _ in range((h[6]>>12)&15):
            token,p=string(raw,p)
            links.append(token)
        words=struct.unpack_from(f"<{h[6]&255}I",raw,p)
        owners[i]=Owner(name,tuple(links),words,h[5],h[2],h[3],h[4])
    return owners


def verify_routes(raw, o):
    # Confirm the complete saved event table's header and records, including
    # absence of a saved event on the earlier highway Load's gate 724.
    h=raw.index(b"<<<<")
    require(struct.unpack_from("<I",raw,h+8)==(13,)
            and struct.unpack_from("<I",raw,h+16)==(105,), "wrong event table/layout")
    p,events=238476,[]
    for _ in range(105):
        words=struct.unpack_from("<12I",raw,p)
        name,p=string(raw,p+48)
        _,p=string(raw,p+36)
        p+=8
        events.append((*words[:3],name))
    require(p==249844 and events[5]==(727,288<<16,320<<16,"generation5")
            and events[50]==(991,288<<16,320<<16,"generation9rt")
            and not any(gate==724 for gate, *_ in events), "wrong producer or consumer event")

    def onsamepin(a,b):
        x,y=o[a],o[b]
        return x.page==y.page and x.y==y.y-1 and max(x.x,y.x)<min(x.x+x.width,y.x+y.width)
    for a,b in ((722,725),(723,725),(725,727),(720,723),(718,720),(717,718),
                (716,717),(715,716),(721,724),(979,982),(982,983),(983,987),
                (987,991),(991,996)):
        require(onsamepin(a,b), f"stage {a} not under {b}")
    require(o[722].x<o[723].x and o[722].links==(o[996].name,)
            and o[983].links==(o[729].name,) and o[987].links==(o[730].name,)
            and o[721].links==(o[729].name,), "target or sibling order changed")
    require(o[729].words==(8,8,1) and o[730].words==(7,7,1)
            and o[979].words[:3]==(1,3,0xff808080)
            and o[982].words==(5,0xff204020,7,0x008c8c8c), "writer parameters changed")
    require(o[715].words==(0,7) and o[716].words==(0x10100,2,0,0,0,*([0x42600000]*3))
            and o[707].links==(o[731].name,) and o[707].words==(1,0)
            and o[717].links==(o[732].name,) and o[717].words==(0,0),
            "mask selection or final all-face material bind changed")
    require(o[731].words==o[732].words and len(o[732].words)==64, "unexpected material roles")
    for mat,target in ((731,729),(732,730)):
        n=o[mat]
        require(n.links==(o[target].name,o[359].name,*[""]*5)
                and n.words[0]==0x340 and n.words[1:4]==(0,0,0)
                and n.words[4:8]==(3,3,0,0)
                and n.words[8:21]==(0,0x10,0,0x40,0x30,*[0]*8)
                and n.words[28]==0xffffffff and n.words[48:50]==(513,2),
                "expected static unlit COLOR0, MUL(TEX0), SUB(TEX1) with fog")


def derive(raw):
    require(hashlib.sha256(raw).hexdigest()==PIN, "expected final 1.01 project")
    o=read_owners(raw)
    verify_routes(raw,o)
    require(o[359].name=="tex.BWRect" and not o[359].links, "wrong editable image owner")
    for a,b in ((346,351),(351,353),(353,357),(357,359)):
        require(o[a].page==o[b].page and o[a].y+1==o[b].y
                and max(o[a].x,o[b].x)<min(o[a].x+o[a].width,o[b].x+o[b].width),
                "wrong bitmap source operator order")
    width,height,color=o[346].words
    require((width,height,color)==(10,10,0xff000000),"wrong static base")
    glows=[]
    for i,pigment in ((351,0xffffffff),(353,0xff000000)):
        words=o[i].words
        require(words[2:4]==(0,0) and words[6]==pigment and words[9:]==(0,0),
                "expected zero-radius default ordered brushes with no wrap")
        cx,cy,rx,ry,hx,hy=floats(words[:6])
        alpha,power=floats(words[7:9])
        glows.append(dict(center=[cx,cy],radius=[rx,ry],half_size=[hx,hy],
                          rgba8=[(pigment>>i)&255 for i in (16,8,0,24)],
                          alpha=alpha,power=power,wrap=0))
    transform=o[357].words
    require(transform[:1]==(0,) and transform[5:]==(0,0,0),"expected one wrapped affine with unchanged extent")
    return dict(width=1<<width,height=1<<height,base_rgba8=[0,0,0,255],glows=glows,
                transform_mul=None,final_affine=[*floats(transform[:5]),transform[5]])


def saturated_probe(program,x,y):
    # Far from filter edges only. Zero-radius brushes saturate their core
    # and leave everything outside it unchanged. Avoid any legacy gamma or
    # compiled output equivalence claim at interpolated edge texels.
    a,b,c,d,tx,ty,_=texture.fixed_affine(program.final_affine,program.width) if program.final_affine else (
        65536,0,0,65536,0,0,0)
    colors=set()
    for dy in (0,1):
        for dx in (0,1):
            u=((a*x+c*y+tx)//65536+dx)%program.width
            v=((b*x+d*y+ty)//65536+dy)%program.height
            color=program.base
            for g in program.glows:
                if all(abs(p-center*n)<=half*n for p,center,half,n in zip(
                        (u,v),g.center,g.half_size,program.extent,strict=True)):
                    color=g.color
            colors.add(color)
    require(len(colors)==1,"chosen control crosses a bilinear edge")
    return colors.pop()


def validate(recipe):
    program=texture.read(recipe)
    payload=texture.payload(program,1,0)
    require(texture.decode(payload)==(1,0,program),"stock image program wire changed")
    expected=[("Glow",1024**2),("Affine",1024**2),("Store",1024**2)]
    expected.extend(("Mip",n*n) for n in (512,256,128,64,32,16,8,4,2,1))
    require(list(texture.stage_roles(program))==[(f"RetainedImageProgram{k}CS",n) for k,n in expected],
            "stock image schedule or mip extents changed")
    # Stored 1.045f inverse and centered origin in the original Rotate's 16:16 domain.
    require(texture.fixed_affine(program.final_affine,1024)==(
        62714,0,0,62714,1444864,1444864,0),"unexpected static affine")
    # Distinct recipe failures: no affine widens the border at x=40, and
    # reversing brush order wrongly turns the center white.
    require(saturated_probe(program,8,512)==0xffffffff
            and saturated_probe(program,40,512)==saturated_probe(program,512,512)==0xff000000,
            "original static rim/field footprint changed")
    no_affine=texture.read(dict(recipe,final_affine=None))
    reverse=texture.read(dict(recipe,glows=recipe["glows"][::-1]))
    require(saturated_probe(no_affine,40,512)==saturated_probe(reverse,512,512)==0xffffffff,
            "the independent affine/order witnesses no longer discriminate")
    return program


def check_stock_entry(recipe, program):
    # Existing retained v16 shell only for stock graph admission. Its unrelated
    # material/lighting remains a fixture; no consumer output is rendered.
    fixture=REPO/"samples/theta/tripod_array.nwgraph"
    original=fixture.read_bytes()
    doc=compiler.load_graph(fixture)
    input_node=doc.nodes["image_grid"]
    require(doc.nodes["render"].inputs["image_3"]==("image_grid","out")
            and (input_node.operator_id,input_node.version)==("nw.texture.channels15","4.0.0"),
            "wrong stock admission slot")
    input_node.params["recipe"]=[json.dumps(recipe,separators=(",",":"))]
    with tempfile.TemporaryDirectory() as tmp:
        graph=Path(tmp)/"static-bwrect-admission.nwgraph"
        graph.write_text(compiler.emit_semantic_graph_text(doc),encoding="utf-8")
        review=subprocess.run([sys.executable,"-B",str(REPO/"tools/nodewerkc.py"),"validate",str(graph)],
                              capture_output=True,text=True,check=True)
        status=json.loads(review.stdout)
        require(status["valid"] and not status["diagnostics"],"stock entry rejected texture payload")
        scene=retained.read(compiler.load_graph(graph))
    require(scene.image[3]==program and fixture.read_bytes()==original,"stock reader lost source input or changed the fixture")
    return status["semantic_digest"]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project",type=Path)
    parser.add_argument("--engine",type=Path,help="optional original werkkzeug3 root at the recorded Farbrausch commit")
    parser.add_argument("--write",type=Path,help="write only the independently editable static image recipe")
    args=parser.parse_args()
    recipe=derive(args.project.read_bytes())
    if args.engine:
        for path,digest in PLAYER.items():
            require(hashlib.sha256((args.engine/path).read_bytes()).hexdigest()==digest,
                    f"mismatched original implementation: {path}")
    if args.write:
        with args.write.open("x",encoding="utf-8",newline="\n") as out:
            out.write(json.dumps(recipe,indent=2)+"\n")
    else:
        require(json.loads(ASSET.read_bytes())==recipe,"checked-in BWRect differs from the original")
    print(check_stock_entry(recipe,validate(recipe)))


if __name__=="__main__":
    main()
