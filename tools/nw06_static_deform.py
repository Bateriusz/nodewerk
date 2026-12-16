"""Bounded source grammar for assembly5 placement steps."""

def steps(raw, at, srt):
    from nw06_raster import object_exact, vector
    from nw06_retained import _list, fail
    from nw06_static_group import _steps

    result = []
    nonlinear = False
    for row in _list(raw, 0, 12, at):
        op = row.get("op") if type(row) is dict else None
        if op in ("bend", "perlin_displace"):
            if nonlinear:
                fail(at, "one nonlinear step per placement")
            nonlinear = True
            if op == "bend":
                object_exact(row, ("op", "a", "b"), at)
                result.append(dict(op=op, a=srt(row["a"], at), b=srt(row["b"], at)))
            else:
                object_exact(row, ("op", "domain_scale", "amplitude"), at)
                result.append(dict(op=op, domain_scale=vector(row["domain_scale"], 3, .25, 8, at),
                                   amplitude=vector(row["amplitude"], 3, -1/64, 1/64, at)))
        else:
            if nonlinear and op == "uv_project":
                fail(at, "cubic projection must precede nonlinear geometry")
            result.extend(_steps([row], at))
    return tuple(result)
