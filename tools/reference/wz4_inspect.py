#!/usr/bin/env python3
"""Read only the WZ4 v11/v12 interchange records used by the pinned cube files.

No script evaluation, plug-in/loading, rendering or automatic content import.
The source identities for the independent record model are documented in the
analysis. File and collection bounds intentionally scope this reference tool.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path, PureWindowsPath
import re
import struct
import sys


SHA256 = {
    "fr-062_party.wz4": "f9fec3ac2cabe5864d2a195e37494a17e8cd9fc0b255d00f85b89a2811e65197",
    "fr-062_texts_kb.wz4": "3b6667a8aa9b266c8fbc6e8049cb2302e41e08b1218b35b34eb54f3570e2f8fe",
}


class Read:
    def __init__(self, path):
        with path.open("rb") as file:
            self.data = file.read(1024**2 + 1)
        if len(self.data) > 1024**2:
            raise ValueError("outside admitted reference size")
        self.at = 0

    def bytes(self, count):
        start = self.at
        end = start + count
        if not (0 <= start <= end <= len(self.data)):
            raise ValueError(f"{start:#x}: truncated record ({count} bytes)")
        self.at = end
        return self.data[start:end]

    def word(self):
        return struct.unpack("<I", self.bytes(4))[0]

    def integer(self):
        return struct.unpack("<i", self.bytes(4))[0]

    def numbers(self, count):
        return list(struct.unpack(f"<{count}I", self.bytes(count * 4)))

    def count(self, limit=65536):
        n = self.word()
        if n > limit:
            raise ValueError(f"{self.at-4:#x}: invalid count {n}")
        return n

    def string(self):
        n = self.count()
        text = self.bytes(n * 2).decode("utf-16-le", errors="strict")
        self.bytes(-self.at % 4)
        return text

    def begin(self, which, versions):
        start = self.at
        if self.bytes(4) != b"<<<<" or self.word() != which:
            raise ValueError(f"{start:#x}: expected record {which:#x}")
        v = self.word()
        if v not in versions:
            raise ValueError(f"{start:#x}: unsupported record version {v}")
        return v

    def end(self):
        start = self.at
        if self.bytes(4) != b">>>>":
            raise ValueError(f"{start:#x}: footer missing")


def options(r):
    version = r.begin(0x0002001f, (10,))
    opts = dict(version=version, relative_path=r.string(), title=r.string())
    opts["texture_quality"], opts["detail"], opts["beats_per_second_q16"] = r.numbers(3)
    opts["music"] = r.string()
    opts["at_beat"], opts["duration_beats"], opts["output_width"], opts["output_height"] = r.numbers(4)
    opts["page"], opts["packs"] = r.string(), r.string()
    r.end()
    return opts


def op(r, key, depth=0):
    if depth > 16:
        raise ValueError("embedded operator nesting too deep")
    at = r.at
    version = r.begin(0x00040008, (12,))
    store, operator, kind = r.string(), r.string(), r.string()
    reserved = r.word()
    if reserved:
        raise ValueError(f"{at:#x}: unexpected extension")
    words = r.numbers(r.count(4096))
    strings = [r.string() for _ in range(r.count(128))]
    links = []
    for slot in range(r.count(128)):
        name, selector, has_default = r.string(), r.word(), r.word()
        if has_default not in (0, 1):
            raise ValueError(f"{r.at:#x}: invalid optional default marker")
        link = {"slot":slot, "name":name, "selector":selector}
        if has_default:
            link["default"] = op(r, f"{key}/default-{slot}", depth + 1)
        links.append(link)
    columns, rows = r.count(4096), r.count()
    if columns * rows > 65536:
        raise ValueError(f"{r.at:#x}: excess array")
    array = [r.numbers(columns) for _ in range(rows)]
    script_visible = r.word()
    script = r.string()
    script_words = [r.numbers(4) for _ in range(r.count(4096))]
    script_values = [{"words":row, "string":r.string()} for row in script_words]
    r.end()
    return dict(id=key, at=at, version=version, store=store, operator=operator, kind=kind,
                words=words, strings=strings, links=links, array=array, script=script,
                script_visible=script_visible, script_values=script_values)


def document(path):
    r = Read(path)
    version = r.begin(0x00040007,(11,))
    page_count = r.count(128)
    declarations=[]
    for i in range(page_count):
        stacks, trees, level, flags, locked=r.numbers(5)
        if stacks + trees > 4096:
            raise ValueError(f"{r.at:#x}: excess page operators")
        declarations.append((stacks,trees,level,flags,locked))
    obsolete = r.count()
    if obsolete != 0:
        raise ValueError(f"{r.at:#x}: unsupported obsolete imports")
    opt=options(r)
    pages=[]
    for i,(stacks,trees,level,flags,locked) in enumerate(declarations):
        name=r.string()
        tree, scroll_x, scroll_y=r.numbers(3)
        if tree not in (0,1) or (stacks and tree) or (trees and not tree):
            raise ValueError(f"page {i}: inconsistent stack/tree")
        nodes=[]
        for j in range(stacks):
            coords = [r.integer() for _ in range(6)]
            o=op(r,f"p{i:02}/s{j:03}")
            o["coords"]=dict(zip(("x","y","width","height","bypass","hidden"),coords,strict=True))
            nodes.append(o)
        for j in range(trees):
            lev, fl=r.numbers(2)
            o=op(r,f"p{i:02}/t{j:03}")
            o["tree"]={"level":lev,"flags":fl}
            nodes.append(o)
        pages.append(dict(id=f"p{i:02}",name=name,tree=bool(tree),page_level=level,page_flags=flags,
                          write_protected=bool(locked),scroll=[scroll_x,scroll_y],nodes=nodes))
    includes=[r.string() for _ in range(r.count(128))]
    page_order=[r.string() for _ in range(r.count(256))]
    if r.at != len(r.data):
        raise ValueError(f"{r.at:#x}: unparsed trailing {len(r.data)-r.at} bytes")
    return dict(version=version,source=path.name,bytes=len(r.data),sha256=hashlib.sha256(r.data).hexdigest(),
                options=opt,includes=includes,page_order=page_order,pages=pages)



def bind_document(doc, catalog):
    """Connect the admitted cube stack graphs and document real dependencies."""
    declarations = {(d["output_type"], d["name"]): d for d in catalog["operators"]}
    nodes = {}
    stores = {}

    def add(o):
        if o["id"] in nodes:
            raise ValueError(f"duplicate node {o['id']}")
        d = declarations.get((o["kind"], o["operator"]))
        if d is None:
            raise ValueError(f"unrecognized declaration: {o['id']}")
        o["catalogue"] = d["key"]
        o["catalogue_location"] = d["source"]
        o["layout_ports"] = [dict(p) for p in d["inputs"]]
        o["catalogue_parameters"] = [dict(p) for p in d["parameters"]["fields"]]
        nodes[o["id"]] = o
        o["layout_dependencies"] = []
        if o["store"] and re.fullmatch(r"[_a-zA-Z-][_a-zA-Z0-9.:-]*",o["store"]) and "comment" not in d["declared_flags"]:
            if o["store"] in stores:
                raise ValueError(f"duplicate name {o['store']}")
            stores[o["store"]] = o["id"]
        for link in o["links"]:
            if "default" in link:
                add(link["default"])

    for p in doc["pages"]:
        if p["tree"] and p["nodes"]:
            raise ValueError("unadmitted graph: nonempty tree page")
        for o in p["nodes"]:
            add(o)
        # Stack wires flow from lower y to the next vertically adjacent cell
        # and overlap by at least one column, with left-to-right input order.
        active = [o for o in p["nodes"] if not o["coords"]["hidden"] and
                  o["operator"] not in ("Comment",)]
        for dst in active:
            c = dst["coords"]
            src = [o for o in active if o["coords"]["y"] + o["coords"]["height"] == c["y"]
                   and o["coords"]["x"] + o["coords"]["width"] > c["x"]
                   and o["coords"]["x"] < c["x"] + c["width"]]
            src.sort(key=lambda o:(o["coords"]["x"],o["id"]))
            dst["layout_dependencies"] = [o["id"] for o in src]

    def unbypass(key):
        edge = nodes[key]
        if edge.get("coords",{}).get("bypass"):
            prev = edge["layout_dependencies"]
            return unbypass(prev[0]) if prev else None
        return key

    for o in nodes.values():
        d = declarations[o["kind"],o["operator"]]
        o["dependencies"] = []
        o["unresolved"] = []
        pos = [k for k in map(unbypass,o["layout_dependencies"]) if k is not None]
        used = 0
        # The serialized 2009 instances sometimes predate optional inputs of
        # the pinned declarations. Camera's slot 0 is fixed named RenderTarget
        # (differs from stored generic zero); render children are variadic.
        ports = o["layout_ports"]
        serialized = o["links"]
        if len(ports) != len(serialized) and (o["kind"],o["operator"]) not in (
            ("Wz4Render","Camera"),("Wz4Render","Layer2D"),
            ("Wz4Particles","Ballistic"),("Wz4Particles","Lissajous"),
        ):
            raise ValueError(f"{o['id']}: unexpected port schema drift")
        for i, port in enumerate(ports):
            link = serialized[i] if i < len(serialized) else {"slot":i,"name":"","selector":0}
            select, name = link["selector"],link["name"]
            if (o["kind"],o["operator"],i) == ("Wz4Render","Camera",0):
                select=1 # fixed named port in the pinned declaration
            key, policy = None, "stack"
            if select == 0:
                if used < len(pos):
                    key=pos[used]
                    used+=1
            elif select == 1:
                if name:
                    if ":" in name:
                        raise ValueError(f"{o['id']}: unadmitted named extraction")
                    key=stores.get(name)
                    if key is None:
                        o["unresolved"].append({"slot":i,"name":name,"reason":"missing named source"})
                policy="named"
            elif select == 2:
                policy="disconnected"
            elif 0 <= select-3 < len(pos):
                key=pos[select-3]
            if key is None and "default" in link:
                key=link["default"]["id"]
                policy="default"
            if key is not None:
                o["dependencies"].append({"slot":i,"type":policy,"to":key})
            elif port["connection"] == "required":
                o["unresolved"].append({"slot":i,"reason":"required value unbound"})
        if used < len(pos):
            if ports and ports[-1]["variadic"]:
                for more, key in enumerate(pos[used:]):
                    o["dependencies"].append({"slot":len(ports)+more,"type":"stack-variadic","to":key})
            else:
                o["unresolved"].append({"reason":"extra adjacent inputs","ids":pos[used:]})

    def closure(roots):
        seen=set()
        fringe=list(roots)
        while fringe:
            k=fringe.pop()
            if k not in seen:
                seen.add(k)
                fringe.extend(dependency["to"] for dependency in nodes[k]["dependencies"])
        return sorted(seen)

    roots = {k:stores[k] for k in ("root","loading","Export_All") if k in stores}
    reachable = closure([roots[k] for k in ("root","loading") if k in roots])
    exports = sorted(o["id"] for o in nodes.values() if o["operator"]=="Export" and o["kind"]=="Texture2D")
    for o in nodes.values():
        if o["kind"]=="Texture2D" and o["operator"] in ("Import","Export"):
            o["texture_file"] = PureWindowsPath(o["strings"][0]).name
    doc["roots"]=roots
    doc["reachable_from_playback"]=reachable
    doc["texture_generation"]=closure(exports)
    doc["texture_writers"] = {nodes[k]["texture_file"] : closure([k]) for k in exports}
    doc["texture_exports"]=exports
    doc["reachable_counts"]=dict(Counter(f"{nodes[k]['kind']}.{nodes[k]['operator']}" for k in reachable))
    doc["unresolved_playback"]={k:nodes[k]["unresolved"] for k in reachable if nodes[k]["unresolved"]}
    return doc

def reference_inventory(source, catalogue):
    """Emit the audit projection, not the original script expressions or assets."""
    if catalogue.get("source_revision") != "8c8f82c2ae01133370e649bbc05916e7aceecadd":
        raise ValueError("the cube reference inventory requires the pinned WZ4 catalogue")
    d = bind_document(document(source), catalogue)
    if SHA256.get(d["source"]) != d["sha256"]:
        raise ValueError("the cube source does not match the pinned identity")
    all_nodes = {}

    def add(o):
        all_nodes[o["id"]] = o
        for link in o["links"]:
            if "default" in link:
                add(link["default"])

    for p in d["pages"]:
        for node in p["nodes"]:
            add(node)
    selected = set(d["reachable_from_playback"] + d["texture_generation"])
    if d["unresolved_playback"] or any(all_nodes[k]["unresolved"] for k in d["texture_generation"]):
        raise ValueError("unresolved explicit playback or text-generator dependencies")

    def compact(node):
        row = {k: node[k] for k in ("id", "at", "kind", "operator", "catalogue", "dependencies")}
        if node["store"]:
            row["store"] = node["store"]
        if "texture_file" in node:
            row["texture_asset"] = node["texture_file"]
        if scripts := [s for s in (*node["strings"], node["script"]) if "=" in s or ";" in s]:
            row["script_text_sha256"] = [hashlib.sha256(s.encode()).hexdigest() for s in scripts]
        row["parameter_word_count"] = len(node["words"])
        row["parameter_string_count"] = len(node["strings"])
        if node["array"]:
            row["parameter_array_entries"] = len(node["array"])
        if node["kind"] == "Wz4Render" and node["operator"] == "Clip":
            words = node["words"]
            a, b = [struct.unpack("<f",struct.pack("<I",n))[0] for n in words[:2]]
            row["clip"] = {"start_beat": a, "length_beats": b, "track":words[2],
                           "render_pass":words[4], "enabled":bool(words[7]), "flag_word": words[3]}
        return row

    pages = []
    for p in d["pages"]:
        by_page = [o for k, o in all_nodes.items() if k.startswith(p["id"] + "/")]
        selection = [compact(o) for o in by_page if o["id"] in selected]
        pages.append({
            "id":p["id"], "name":p["name"], "placed_nodes":len(p["nodes"]),
            "embedded_defaults":len(by_page) - len(p["nodes"]),
            "shown":selection, "showing_playback":sum(o["id"] in d["reachable_from_playback"] for o in by_page),
        })
    return {
        "format":"nw19.fr062.source-inventory.v1",
        "source":d["source"], "source_bytes":d["bytes"], "source_sha256":d["sha256"],
        "document_version":d["version"], "options_version":d["options"]["version"],
        "reference_commit":catalogue["source_revision"], "roots":d["roots"],
        "playback_static_reachability":d["reachable_from_playback"], "playback_counts":d["reachable_counts"],
        "texture_writers":d["texture_writers"], "includes":d["includes"], "page_order":d["page_order"],
        "clock":{"start_beat":d["options"]["at_beat"], "duration_beats":d["options"]["duration_beats"],
                 "beat_frequency_q16":d["options"]["beats_per_second_q16"],
                 "editor_raster":[d["options"]["output_width"],d["options"]["output_height"]],
                 "music_basename":PureWindowsPath(d["options"]["music"]).name},
        "pages":pages,
    }


def serialize_inventory(inv):
    head = json.dumps({key: inv[key] for key in inv if key != "pages"}, sort_keys=True, indent=2)
    pages = []
    for page in inv["pages"]:
        obj = json.dumps({key: page[key] for key in page if key != "shown"}, sort_keys=True, separators=(",",":"))
        records = [json.dumps(row, sort_keys=True, separators=(",",":")) for row in page["shown"]]
        pages.append("    " + obj[:-1] + ',"shown":[' +
                     ("\n      " + ",\n      ".join(records) + "\n    " if records else "") + "]}")
    return head[:-2] + ',\n  "pages": [\n' + ",\n".join(pages) + "\n  ]\n}\n"


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--output", type=Path, help="write exact UTF-8/LF bytes directly to this file")
    args=parser.parse_args()
    catalogue = args.catalog.read_bytes()
    parsed = reference_inventory(args.source, json.loads(catalogue))
    parsed["catalogue_sha256"] = hashlib.sha256(catalogue).hexdigest()
    # This report is compared to the committed bytes, including on Windows.
    encoded = serialize_inventory(parsed).encode("utf-8")
    if args.output is not None:
        args.output.write_bytes(encoded)
    else:
        sys.stdout.buffer.write(encoded)


if __name__=="__main__":
    main()
