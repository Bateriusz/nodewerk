"""Fold shared authored geometry once in dependency order without expanding references."""
from __future__ import annotations
import math
import nw13_geometry as geom


def postorder(root, children, token):
    result=[];color={};todo=[(root,False)]
    while todo:
        r,leaving=todo.pop()
        k=token(r)
        if leaving:
            color[k]=2;result.append(r);continue
        if color.get(k)==1:raise geom.GeometryError(f"geometry cycle at {k}")
        if color.get(k)==2:continue
        color[k]=1;todo.append((r,True))
        todo.extend((c, False) for c in reversed(tuple(children(r))))
    return result


def prepare(root, definitions, selected):
    options=dict(selected or {})
    if set(options)-geom.Budget().to_dict().keys():raise geom.GeometryError("unknown geometry budget option")
    for key,value in options.items():
        if type(value) is not int or not 1<=value<2**63:raise geom.GeometryError(f"geometry {key} must be a positive 63-bit budget")
    # Depth and theoretical instances describe topology; neither is an
    # allocation. Explicit smaller artist/host policies remain enforceable.
    defined=geom.Budget(**({k:2**63-1 for k in geom.Budget().to_dict()} |
                          {"max_memory_bytes":64*1024**2,"max_evaluation_steps":4*1024**2} | options))
    def check(label,amount,limit,key):
        if amount>limit:
            codes={"max_nodes":"geometry_node_budget_exceeded","max_depth":"geometry_recursion_exceeded",
                   "max_memory_bytes":"geometry_memory_budget_exceeded","max_evaluation_steps":"geometry_evaluation_budget_exceeded",
                   "max_generated_primitives":"geometry_generated_geometry_budget_exceeded","max_repetition_instances":"geometry_repetition_budget_exceeded"}
            message=f"{key} {label}: requires {amount}, available {limit}; reuse geometry or select a suitable {label} budget"
            raise geom.GeometryError(message,[geom._diagnostic(codes[label],message,required=amount,available=limit)])
    validation=geom.Budget(**{k:2**63-1 for k in defined.to_dict()})
    normalized={}; metrics={}; rows=[]; memory=0
    for node in definitions:
        key=node["id"]; children=[c["id"] for c in node["children"]]
        op="nw.geom.union" if node["operator"]=="nw.geom.library" else node["operator"]
        rec={**node,"operator":op,"children":[normalized[c] for c in children]}
        params=node["parameters"]
        geom._prepare_node(rec,validation,0,{"nodes":0,"generated_primitives":0,"repetition_instances":0},descend=False)
        factor=math.prod(params["counts"]) if op=="nw.geom.repeat" else 1
        simple=op=="nw.geom.repeat" and rec["children"][0]["operator"] in {"nw.geom.box","nw.geom.sphere"}
        depth=1+max((metrics[c][0] for c in children),default=-1)
        instances=factor*max((metrics[c][1] for c in children),default=1)
        primitives=factor*sum((metrics[c][2] for c in children),0) if children else 1
        loft=geom.loft_profile(params) if op=="nw.geom.section_loft" else None
        evals=(loft.work if loft else 1)+(1 if simple else factor)*sum(metrics[c][3] for c in children)
        row=[key,op,params,children]; rows.append(row)
        # Actual canonical records plus materialized Python metadata estimate.
        memory+=len(geom.canonical_json_bytes(row))+512+8*len(children)+(loft.memory if loft else 0)
        check("max_memory_bytes",memory,defined.max_memory_bytes,key)
        check("max_nodes",len(rows),defined.max_nodes,key);check("max_depth",depth,defined.max_depth,key)
        check("max_repetition_instances",instances,defined.max_repetition_instances,key)
        check("max_generated_primitives",primitives,defined.max_generated_primitives,key)
        # The assembly library has no executable field. Non-library field
        # evaluation is bounded separately, including real repeat fan-out.
        if node["operator"]!="nw.geom.library":check("max_evaluation_steps",evals,defined.max_evaluation_steps,key)
        metrics[key]=depth,instances,primitives,evals;normalized[key]=rec
    key=root["id"]; rec=normalized[key]
    stats={"nodes":len(rows),"depth":metrics[key][0],"generated_primitives":metrics[key][2],
           "repetition_instances":metrics[key][1],"evaluation_steps":metrics[key][3],"memory_bytes":memory}
    compact={"schema_version":1,"root_id":key,"definitions":rows,"budget":options}
    out=geom.PreparedGeometry(compact,rec,defined,stats,geom.bounds_node(rec),
                {op:geom.contract_hash(op) for op in {r[1] for r in rows}})
    return out


def from_document(doc, selected=None,*,local_labels=False):
    if doc.get("format",geom.FORMAT)!=geom.FORMAT or doc.get("schema_version")!=geom.SCHEMA_VERSION:
        raise geom.GeometryError("unsupported geometry document format/version; migrate v0 explicitly")
    root=doc.get("root")
    if not isinstance(root,dict):raise geom.GeometryError("geometry document root must be an object")
    rows=postorder(root,lambda n:n.get("children",()),id)
    normalized={}; identifiers=set()
    for number,n in enumerate(rows):
        ident=n.get("id",f"__anonymous_{number}")
        if ident in identifiers:
            if not local_labels:raise geom.GeometryError(f"duplicate geometry definition {ident}")
            # Geometry JSON uses nested values, not textual references. Legacy
            # local labels need not be unique; film graph node IDs must be.
            ident=f"__instance_{number}_{ident}"
            while ident in identifiers:ident="_"+ident
        identifiers.add(ident)
        normalized[id(n)]={"id":ident,"operator":geom._operation(n),"version":n.get("version",geom.OPERATOR_VERSION),
                           "parameters":n.get("parameters",{}),"children":[normalized[id(c)] for c in n.get("children",())]}
    return prepare(normalized[id(root)],normalized.values(),selected if selected is not None else doc.get("budget",{}))
