#!/usr/bin/env python3
"""NW-144 R2 scratch spike: conservative optimized DXIL structural comparison.

This is NOT a shader validator, a semantic equivalence checker, or Stage 2
qualification. Unknown shapes fail closed. No workflow/package changes.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time

HEAD = "8c23abf7d12f873b665cdf6a4e2ad3f12429bdf1"
BASE = "c6d9020c04bb3f3d7eb95c4f8557652ae379adda"
PIN = "1.8.2407"
STOCK_GRAPH = "fixtures/release-samples/joint-material-layers/stock.nwgraph"
STOCK_GRAPH_BLOB = "262107d6eca521bb5135b557e283c9f73d82f55b"
FLAGS = ("-T", "cs_6_0", "-E", "CSMain", "-HV", "2021", "-O2",
         "-Qstrip_reflect", "-Qstrip_debug")
STORE = "@dx.op.bufferStore.i32"
ANCHOR = "outputImage.Store4((pixel.x+FRAME_WIDTH*pixel.y)*16,asuint(float4(color,1)));"
CLIP = "float rayEnd=hit.distance;"
# No legal unquoted LLVM local name contains '#'. These are comparator IDs,
# not rewritten IR to be executed. Only numbered locals are alpha-renamed.
NUMERIC = re.compile(r"(?<![A-Za-z0-9_.$-])%([0-9]+)(?![A-Za-z0-9_.$-])")
LOCAL = r"%(?:#[0-9]+|[A-Za-z_.$-][A-Za-z0-9_.$-]*)"
DEF = re.compile(rf"^({LOCAL})\s*=\s*(.+)$")
WORD = re.compile(rf"^i32 (?:{LOCAL}|-?[0-9]+)$")
REF = re.compile(LOCAL + r"(?![A-Za-z0-9_.$-])")
OLD_LABEL = re.compile(r"^\s*;\s*<label>:(\d+)\b(?:\s*;.*)?\s*$")
NEW_LABEL = re.compile(r"^\s*(\d+):(?:\s*;.*)?\s*$")
# Preserve quoted LLVM symbols literally, including DXC's escaped mangled names.
DEFINE = re.compile(r'^define\b[^@]*@([A-Za-z_.$-][A-Za-z0-9_.$-]*|"(?:[^"\\]|\\[0-9A-Fa-f]{2})+")\([^\n]*\)(?:[^{}]*)\{$')
SHA = re.compile(r"[0-9a-f]{64}")


class Unsupported(ValueError):
    """The bounded spike cannot establish a match for this input."""


def require(condition, message):
    if not condition:
        raise Unsupported(message)


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha_file(path):
    return sha_bytes(path.read_bytes())


def quoted_segments(line):
    """Split quoted LLVM text without treating semicolons/percent as syntax."""
    # LLVM uses backslash-hex escapes. Preserve every quoted byte literally.
    start = 0
    i = 0
    while i < len(line):
        if line[i] != '"':
            i += 1
            continue
        yield False, line[start:i]
        start = i
        i += 1
        while i < len(line) and line[i] != '"':
            if line[i] == '\\':
                i += 1
                require(i < len(line), "unterminated quoted LLVM escape")
            i += 1
        require(i < len(line), "unterminated quoted LLVM token")
        i += 1
        yield True, line[start:i]
        start = i
    yield False, line[start:]


def strip_comment(line):
    # Stop at the first unquoted comment delimiter. The remainder is not IR.
    out = []
    # Scan directly so arbitrary quotes in a comment cannot affect parsing.
    quote = False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == ';' and not quote:
            break
        out.append(ch)
        if ch == '\\' and quote:
            i += 1
            require(i < len(line), "unterminated quoted LLVM escape")
            out.append(line[i])
        elif ch == '"':
            quote = not quote
        i += 1
    require(not quote, "unterminated quoted LLVM token")
    return ''.join(out).strip()


def local_normalize(line, ids):
    def sub(match):
        number = match.group(1)
        if number not in ids:
            ids[number] = len(ids)
        return '%#' + str(ids[number])
    return ''.join(s if quoted else NUMERIC.sub(sub, s)
                   for quoted, s in quoted_segments(line))


@dataclass(frozen=True)
class Module:
    lines: tuple[str, ...]
    entry_lines: tuple[str, ...]
    store_line: int
    store_args: tuple[str, ...]
    store_suffix: str
    canonical_entry_numbers: bool


def module(text):
    require(isinstance(text, str) and '\x00' not in text, "not textual LLVM DXIL")
    lines, entry = [], []
    fn, ids, entries = None, {}, 0
    canonical_entry_numbers = False
    store_line, store_args, store_suffix = None, None, None
    for raw in text.splitlines():
        label = OLD_LABEL.fullmatch(raw) or NEW_LABEL.fullmatch(raw)
        if label:
            require(fn is not None, "numbered block outside a function")
            line = "label " + local_normalize('%' + label.group(1), ids) + ':'
        else:
            require(not re.match(r'^\s*;\s*<label>:', raw), 'unsupported numbered block label')
            line = strip_comment(raw)
            if not line:
                continue
            # Quoted values remain unchanged. Reject synthetic canonical IDs
            # from an input rather than permit an alpha-renaming collision.
            require(not any('%#' in s for q, s in quoted_segments(line) if not q),
                    "input contains reserved comparator token")
            require('<EXPLICIT_TERMINAL_RGB_BITCAST>' not in line,
                    'input contains reserved endpoint token')
            if line.startswith('define '):
                require(fn is None, "nested function definition")
                found = DEFINE.fullmatch(line)
                require(found is not None, "unsupported function header")
                fn, ids = found.group(1), {}
                if fn == 'CSMain':
                    entries += 1
                    require(entries == 1, "duplicate CSMain")
            if fn is not None:
                line = local_normalize(line, ids)
            else:
                require(not any(NUMERIC.search(s) for q, s in quoted_segments(line) if not q),
                        "numbered nonlocal LLVM identifier is unsupported")
        if fn == 'CSMain':
            entry.append(line)
            if STORE + '(' in line:
                require(store_line is None, "multiple CSMain bufferStore.i32 calls")
                # This spike recognizes exactly one SM6.0 Store4 endpoint.
                match = re.fullmatch(r'call void @dx\.op\.bufferStore\.i32\(([^()]*)\)(.*)', line)
                require(match is not None, "unsupported buffer store call syntax")
                args = tuple(x.strip() for x in match.group(1).split(','))
                require(len(args) == 9 and args[0] == 'i32 69' and args[8] == 'i8 15',
                        "not the expected full four-word DXIL bufferStore")
                require(args[1].startswith('%dx.types.Handle '), "unrecognized store handle")
                require(all(WORD.fullmatch(x) for x in args[4:8]),
                        "store contains an unsupported, undefined or non-i32 word")
                store_line, store_args, store_suffix = len(lines), args, match.group(2)
        lines.append(line)
        if line == '}':
            require(fn is not None, "unexpected function close")
            if fn == 'CSMain':
                # local_normalize preserves spelling in its per-function map.
                # %017 aliases %17 in LLVM; the terminal-use proof cannot
                # distinguish them after normalization into different IDs.
                canonical_entry_numbers = all(n == '0' or not n.startswith('0') for n in ids)
            fn = None
    require(fn is None and entries == 1 and store_line is not None,
            "missing closed CSMain or single final Store4")
    for key in ('!dx.shaderModel', '!dx.resources', '!dx.entryPoints'):
        require(any(line.startswith(key + ' =') for line in lines),
                "missing required DXIL metadata: " + key)
    require(any(line.startswith('target triple = "dxil-') for line in lines),
            "missing DXIL target triple")
    # No other bufferStore.i32 call may be hidden in a helper or unsupported
    # multiline syntax; declarations do not execute. Other stores are retained
    # in the exact graph, not erased/abstracted.
    actual_stores = [line for line in lines if STORE + '(' in line
                     and not line.startswith('declare ')]
    require(len(actual_stores) == 1, "additional/unsupported i32 buffer store")
    return Module(tuple(lines), tuple(entry), store_line, store_args, store_suffix, canonical_entry_numbers)


def body_without_payload(m):
    lines = list(m.lines)
    a = m.store_args
    lines[m.store_line] = ('call void ' + STORE + '(' + ', '.join(
        (*a[:4], '<PAYLOAD0>', '<PAYLOAD1>', '<PAYLOAD2>', '<PAYLOAD3>', a[8]))
        + ')' + m.store_suffix)
    return lines


# Opt-in calibration of the exact endpoint lowering seen in DXC 1.8.2407:
# a contiguous triplet of independent float->i32 bitcasts, each consumed
# exactly once by the RGB store. No arithmetic, load, branch, address,
# alpha, helper, metadata, or other instruction may move or disappear.
# The calibrated DXC endpoint uses numbered definitions and operands only.
# These are local_normalize's reserved IDs, not user-spellable LLVM names.
BITCAST_RGB = re.compile(r'^(%#[0-9]+) = bitcast float (%#[0-9]+) to i32$')


def terminal_rgb_bitcasts(m):
    require(m.canonical_entry_numbers, 'unsupported numeric local alias in terminal RGB calibration')
    rgb = m.store_args[4:7]
    require(len(set(rgb)) == 3 and all(w.startswith('i32 %') for w in rgb),
            'RGB terminal bitcasts require three distinct SSA words')
    targets = {w[4:] for w in rgb}
    # Use entry-relative indexing to bind exactly the definition in CSMain,
    # not a same-numbered value from a helper declared earlier in the module.
    start = m.lines.index(m.entry_lines[0])
    found = {}
    for k, line in enumerate(m.entry_lines):
        hit = BITCAST_RGB.fullmatch(line)
        if hit and hit.group(1) in targets:
            require(hit.group(1) not in found, 'duplicate terminal bitcast')
            found[hit.group(1)] = (start + k, hit.group(2))
    require(set(found) == targets, 'RGB endpoint is not three explicit float-to-i32 bitcasts')
    indices = sorted(i for i, _ in found.values())
    require(indices == list(range(indices[0], indices[0] + 3)) and indices[-1] < m.store_line,
            'RGB bitcasts are not a contiguous triplet before the store')
    require(not any(l.startswith('label ') or l.startswith(('br ', 'switch ', 'ret ', 'unreachable'))
                    for l in m.lines[indices[-1]+1:m.store_line]),
            'RGB bitcast triplet and store must share a basic block')
    require(all(v not in targets for _, v in found.values()), 'dependent RGB bitcasts')
    # No other uses of the three results, including the store address/handle,
    # alpha, or control flow. Quoted LLVM text remains literal.
    for k, line in enumerate(m.entry_lines):
        i = start + k
        # A '%' immediately before a quoted token introduces a quoted LLVM
        # local (or type). Its spelling is not handled by this use counter;
        # refuse the calibration rather than silently excluding a use. A '%'
        # inside ordinary quoted metadata or a mangled global is not a local.
        unquoted = [piece for quoted, piece in quoted_segments(line) if not quoted]
        require(not any(piece.endswith('%') for piece in unquoted),
                'quoted local is unsupported in terminal RGB calibration')
        # Every supported numeric occurrence is already a reserved %#N ID.
        # LLVM also accepts e.g. i32%17; the strict normalizer deliberately
        # leaves such unfamiliar boundaries literal. Check every unquoted
        # byte range for a residual %digit, not just tokens matched by REF.
        require(not any(re.search(r'%[0-9]', piece) for piece in unquoted),
                'unnormalized numeric local in terminal RGB calibration')
        if i in indices or i == m.store_line:
            continue
        refs = {n for piece in unquoted for n in REF.findall(piece)}
        require(not (refs & targets), 'terminal bitcast result has a non-RGB use')
    other = (*m.store_args[:4], *m.store_args[7:], m.store_suffix)
    require(not any(targets.intersection(REF.findall(w)) for w in other),
            'terminal bitcast result has a non-RGB store use')
    lines = body_without_payload(m)
    for i in indices:
        lines[i] = '<EXPLICIT_TERMINAL_RGB_BITCAST>'
    # Every mapped value is now the exact operand of a pure bit-preserving
    # conversion. The remaining whole module still compares literally.
    words = tuple(found[w[4:]][1] for w in rgb)
    return lines, (*words, m.store_args[7])


def first_difference(a, b):
    for i, (x, y) in enumerate(zip(a, b), 1):
        if x != y:
            return f"canonical line {i}: shipping={x[:220]!r}; observer={y[:220]!r}"
    return f"canonical line count differs: {len(a)} vs {len(b)}"


def live_definition(m, word, expected_definition):
    """Narrow syntactic def-use witness, NOT semantic/memory liveness."""
    require(WORD.fullmatch(word) is not None and word.startswith('i32 %'),
            "diagnostic word must name an already-live SSA result")
    target = word[4:]
    defs = {}
    for line in m.entry_lines:
        hit = DEF.fullmatch(line)
        if hit:
            require(hit.group(1) not in defs, "duplicate SSA definition")
            defs[hit.group(1)] = line
    require(target in defs and defs[target] == expected_definition,
            "diagnostic word does not match the explicitly identified shipping definition")
    # Walk from actual shipping payload words, excluding types and CFG labels
    # by retaining only identifiers with definitions. Quoted tokens are opaque.
    roots = [x[4:] for x in m.store_args[4:8] if x.startswith('i32 %')]
    queue = [(v, [v]) for v in roots]
    seen = set()
    while queue:
        v, path = queue.pop(0)
        if v in seen or v not in defs:
            continue
        seen.add(v)
        if v == target:
            return [defs[x] for x in path]
        rhs = defs[v].split('=', 1)[1]
        for q, piece in quoted_segments(rhs):
            if not q:
                queue.extend((n, path + [n]) for n in REF.findall(piece)
                             if n in defs and n not in seen)
    raise Unsupported("diagnostic SSA result not in shipping payload's syntactic def-use closure")


@dataclass(frozen=True)
class Verdict:
    status: str
    reason: str
    witness_path: tuple[str, ...] = ()


def compare(shipping, observer, mapping=(0, 1, 2, 3), witness_definition=None, *,
            allow_terminal_rgb_bitcasts=False):
    """Require exact module structure, excluding ONLY explicit Store4 payload mapping.

    Mapping values 0..3 select ordinary shipping words; 'live' selects one
    separately identified shipping-live i32 definition, with an explicit path.
    All other instructions, CFG, calls, constants, metadata and addresses must
    be identical after numbered local/block alpha-renaming. This intentionally
    rejects harmless optimization/reordering that the spike cannot prove.
    The opt-in terminal RGB calibration admits only a proved reordering of
    the three independent, single-use, bit-preserving output conversions.
    """
    try:
        require(len(mapping) == 4 and all((type(x) is int and 0 <= x < 4) or x == 'live'
                                        for x in mapping), "invalid endpoint map")
        require(mapping.count('live') <= 1, "at most one explicit diagnostic word")
        require(('live' in mapping) == bool(witness_definition),
                "a live mapping needs one exact canonical shipping definition")
        # Do not silently drop all authentic color words in this prototype.
        require(all(i in mapping for i in (0, 1, 2)), "must preserve every shipping RGB word")
        a, b = module(shipping), module(observer)
        aa, bb = body_without_payload(a), body_without_payload(b)
        # A narrowly scoped, explicitly requested endpoint proof, separate
        # from the ordinary strict mode. Only a permutation of all RGB words
        # with unchanged alpha may use this calibration rule.
        if (allow_terminal_rgb_bitcasts and tuple(mapping) != (0, 1, 2, 3)
                and mapping[3] == 3 and set(mapping[:3]) == {0, 1, 2}):
            try:
                ax, aw = terminal_rgb_bitcasts(a)
                bx, bw = terminal_rgb_bitcasts(b)
            except Unsupported:
                pass  # The original strict rule still applies; no relaxation.
            else:
                if ax != bx:
                    return Verdict('MISMATCH', first_difference(ax, bx))
                if tuple(aw[i] for i in mapping) != bw:
                    return Verdict('MISMATCH', 'explicit terminal RGB bitcast operand mapping differs')
                if aw == bw:
                    return Verdict('INCONCLUSIVE', 'RGB bitcast mapping made no observable change')
                return Verdict('STRUCTURAL_MATCH',
                    'whole textual DXIL matches with explicit single-use terminal RGB bitcast mapping; stock calibration only')
        if aa != bb:
            return Verdict('MISMATCH', first_difference(aa, bb))
        path = ()
        for i, src in enumerate(mapping):
            actual = b.store_args[4 + i]
            if src == 'live':
                require(actual not in a.store_args[4:8],
                        "diagnostic lane merely repeats a shipping output word")
                path = tuple(live_definition(a, actual, witness_definition))
            elif actual != a.store_args[4 + src]:
                return Verdict('MISMATCH', f'endpoint lane {i} does not match shipping lane {src}')
        if tuple(mapping) != (0, 1, 2, 3) and a.store_args[4:8] == b.store_args[4:8]:
            return Verdict('INCONCLUSIVE', 'observer mapping made no observable IR payload change')
        return Verdict('STRUCTURAL_MATCH',
                       'entire textual DXIL module matches modulo numbered locals/blocks and explicit store words; not Stage 2 proof', path)
    except Unsupported as exc:
        return Verdict('INCONCLUSIVE', str(exc))


def run(command, *, cwd=None, timeout=90, evidence=None):
    # Save bounded private diagnostics for the first failure; never retry it.
    def retain(stdout, stderr):
        if evidence is not None:
            evidence.write_bytes(b'STDOUT\n' + (stdout or b'')[:16384] +
                                 b'\nSTDERR\n' + (stderr or b'')[:16384])
    try:
        proc = subprocess.run([str(x) for x in command], cwd=cwd, capture_output=True,
                              check=False, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        retain(exc.stdout, exc.stderr)
        raise Unsupported(f'{Path(str(command[0])).name} timed out after {timeout}s') from exc
    if proc.returncode:
        retain(proc.stdout, proc.stderr)
        raise Unsupported(f'{Path(str(command[0])).name} exited {proc.returncode}' +
                          (f'; private diagnostic: {evidence.name}' if evidence is not None else ''))
    return proc.stdout


def git(repo, *args):
    return run(['git', '-C', repo, *args], timeout=15).decode('utf-8').strip()


def exact_tracked_file(repo, relative):
    oid = git(repo, 'rev-parse', 'HEAD:' + relative)
    require(re.fullmatch(r'[0-9a-f]{40}', oid) is not None, 'not a SHA-1 Git blob')
    data = run(['git', '-C', repo, 'cat-file', 'blob', oid], timeout=15)
    require(hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest() == oid,
            'Git blob identity mismatch: ' + relative)
    require((repo / relative).read_bytes() == data, 'checkout is not literal Git bytes: ' + relative)
    return {'blob': oid, 'sha256': sha_bytes(data)}


def once(source, old, new):
    require(source.count(old) == 1, 'source anchor absent or ambiguous: ' + old)
    return source.replace(old, new, 1)


def stock(args):
    """Opt-in LOCAL scratch experiment, not CI and not a package export."""
    repo = args.repo.resolve(strict=True)
    dxc = args.dxc.resolve(strict=True)
    graph = (repo / args.graph).resolve(strict=True)
    out = args.out.resolve()
    require(not out.exists() and not out.is_relative_to(repo), 'fresh output outside repository required')
    require(graph.is_relative_to(repo) and graph.is_file(), 'fixture must be a tracked graph in the exact checkout')
    relative = graph.relative_to(repo).as_posix()
    require(git(repo, 'rev-parse', 'HEAD') == HEAD, 'wrong PR head')
    require(not git(repo, 'status', '--porcelain', '--untracked-files=all'), 'checkout must be clean')
    require(git(repo, 'ls-files', '--error-unmatch', '--', relative) == relative, 'untracked fixture')
    require(relative == STOCK_GRAPH, 'this spike is scoped to the pinned stock joint-material-layers child')
    sources = {path: exact_tracked_file(repo, path) for path in (relative, 'tools/nw03_compiler.py',
               'tools/offline_shader_pack.py', 'tools/nw13_film.py', 'shaders/nw13/film.hlsl',
               'shaders/nw13/film_prepare.hlsl', 'benchmarks/toolchain-manifest.v1.json')}
    require(sources[relative]['blob'] == STOCK_GRAPH_BLOB, 'wrong stock graph blob')
    require(SHA.fullmatch(args.graph_sha256) and sources[relative]['sha256'] == args.graph_sha256, 'fixture digest mismatch')
    require(SHA.fullmatch(args.dxc_sha256) and sha_file(dxc) == args.dxc_sha256, 'DXC binary digest mismatch')
    started = time.monotonic()
    tree = git(repo, 'rev-parse', 'HEAD^{tree}')
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(repo / 'tools'))
    import nw03_compiler as compiler
    import offline_shader_pack as offline
    require(Path(compiler.__file__).resolve() == repo / 'tools' / 'nw03_compiler.py', 'foreign compiler import')
    require(Path(offline.__file__).resolve() == repo / 'tools' / 'offline_shader_pack.py', 'foreign DXC validator import')
    with dxc.open('rb') as binary:
        magic = binary.read(4)
    require(dxc.suffix.lower() != '.py' and (magic == b'\x7fELF' or magic[:2] == b'MZ'),
            'DXC must be an executable, not a test wrapper')
    version_process = subprocess.run([str(dxc), '--version'], capture_output=True, check=False, timeout=15)
    require(version_process.returncode == 0, 'DXC version query failed')
    version_text = (version_process.stdout + b'\n' + version_process.stderr).decode('utf-8', errors='strict')
    match = re.search(r'([0-9]+\.[0-9]+\.[0-9]+(?:\.[0-9]+)?)', version_text)
    version = match.group(1) if match else 'unknown'
    require((version == PIN or version.startswith(PIN + '.')) and offline.load_pinned_dxc_version(repo) == PIN,
            'wrong repository/DXC version')
    document = compiler.load_graph(graph)
    shaders, diagnostics = compiler.lower_to_fused_hlsl(document, target='cs_6_0', entry_point='CSMain',
                                                        image_width=1920, image_height=1080)
    require(not diagnostics and len(shaders) == 1, 'not a clean single stock primary lowering')
    shader = shaders[0]
    source = shader.hlsl
    for key, value in (('FRAME_WIDTH', 1920), ('FRAME_HEIGHT', 1080),
                       ('RAY_SAMPLES', 1), ('FILM_CAPTURE_DEPTH', 0)):
        require(re.search(rf'^#define {key} {value}(?:u)?\s*$', source, re.M),
                'fixture does not have the expected production setting: ' + key)
    # Calibration: preserve all authentic RGB, simply reverse their endpoint
    # order; the actual current chart is not wired into the stock renderer.
    observer = once(source, ANCHOR, ANCHOR.replace('float4(color,1)', 'float4(color.zyx,1)'))
    negative = once(observer, CLIP, 'float rayEnd=hit.distance*0.5;')
    out.mkdir(parents=True, exist_ok=False)
    report = {'scope': 'stock v1 offline structural calibration only; no chart, package or GPU evidence',
              'head': HEAD, 'tree': tree, 'recorded_pr_base': BASE, 'fixture': relative,
              'graph_sha256': args.graph_sha256, 'literal_source_identities': sources,
              'dxc_binary_sha256': args.dxc_sha256,
              'dxc_version': version, 'flags': list(FLAGS), 'arms': {}, 'tests': {}}
    texts = {}
    stage = 'initial'
    try:
        for name, hlsl in (('shipping', source), ('observer', observer), ('negative_clip', negative)):
            stage = name + '/preflight'
            require(sha_file(dxc) == args.dxc_sha256, 'DXC digest changed')
            directory = out / name
            directory.mkdir()
            hlsl_path = directory / 'shader.hlsl'
            dxil = directory / 'shader.dxil'
            # Same relative names and flags as nw03_compiler._run_dxc, with
            # a local deadline; use the repository's real container validator.
            hlsl_path.write_text(hlsl, encoding='utf-8')
            stage = name + '/compile'
            run([dxc, *FLAGS, '-Fo', 'shader.dxil', 'shader.hlsl'], cwd=directory, timeout=90,
                evidence=directory / 'compile-failure.txt')
            stage = name + '/validate'
            blob = dxil.read_bytes()
            info = offline.validate_dxil_container(blob, allow_test_container=False, reject_debug_reflection=True)
            require(info.get('shader_model') == 'cs_6_0' and not info.get('is_test_container'),
                    'not a real validated cs_6_0 container')
            stage = name + '/disassemble'
            listing = run([dxc, '-dumpbin', 'shader.dxil'], cwd=directory, timeout=30,
                          evidence=directory / 'dump-failure.txt')
            (directory / 'shader.ll').write_bytes(listing)
            texts[name] = listing.decode('utf-8', errors='strict')
            report['arms'][name] = {'hlsl_file_sha256': sha_file(hlsl_path),
                                    'dxil_sha256': sha_file(dxil), 'listing_sha256': sha_bytes(listing),
                                    'dxil_bytes': dxil.stat().st_size}
        stage = 'postflight'
        require(sha_file(dxc) == args.dxc_sha256 and sha_file(graph) == args.graph_sha256,
                'compiler or graph identity changed')
        require(all(exact_tracked_file(repo, p) == expected for p, expected in sources.items()),
                'tracked source identity changed')
        require(git(repo, 'rev-parse', 'HEAD') == HEAD and
                git(repo, 'rev-parse', 'HEAD^{tree}') == tree and
                not git(repo, 'status', '--porcelain', '--untracked-files=all'), 'checkout changed')
        stage = 'compare'
        report['tests']['self'] = asdict(compare(texts['shipping'], texts['shipping']))
        report['tests']['endpoint'] = asdict(compare(texts['shipping'], texts['observer'], (2,1,0,3), allow_terminal_rgb_bitcasts=True))
        report['tests']['clip_negative'] = asdict(compare(texts['shipping'], texts['negative_clip'], (2,1,0,3), allow_terminal_rgb_bitcasts=True))
        # INCONCLUSIVE is not the discriminating negative required for a useful
        # calibration. Any missing test leaves the prototype blocked.
        passed = (report['tests']['self']['status'] == 'STRUCTURAL_MATCH' and
                  report['tests']['endpoint']['status'] == 'STRUCTURAL_MATCH' and
                  report['tests']['clip_negative']['status'] == 'MISMATCH' and
                  report['arms']['negative_clip']['dxil_sha256'] != report['arms']['observer']['dxil_sha256'])
        report['outcome'] = 'STOCK_CALIBRATION_ONLY' if passed else 'BLOCKED'
    except Exception as exc:
        report['outcome'] = 'BLOCKED'
        report['blocker_stage'] = stage
        report['blocker'] = f'{type(exc).__name__}: {str(exc)[:400]}'
    report['elapsed_seconds'] = round(time.monotonic() - started, 3)
    (out / 'receipt.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))
    return 0 if report['outcome'] == 'STOCK_CALIBRATION_ONLY' else 2


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    check = sub.add_parser('check', help='compare textual DXC dump listings; provenance not established here')
    check.add_argument('shipping', type=Path)
    check.add_argument('observer', type=Path)
    check.add_argument('--map', default='0,1,2,3', dest='mapping')
    check.add_argument('--terminal-rgb-bitcasts', action='store_true', help='opt in to stock-only explicit terminal RGB bitcast mapping')
    check.add_argument('--witness-definition', help='exact canonical definition of the mapped live SSA word')
    inspect = sub.add_parser('inspect', help='display canonical listing and store words for manual witness selection')
    inspect.add_argument('listing', type=Path)
    real = sub.add_parser('stock', help='run the bounded real stock calibration outside a clean pinned checkout')
    real.add_argument('--repo', required=True, type=Path)
    real.add_argument('--graph', default=Path(STOCK_GRAPH), type=Path)
    real.add_argument('--graph-sha256', required=True)
    real.add_argument('--dxc', required=True, type=Path)
    real.add_argument('--dxc-sha256', required=True)
    real.add_argument('--out', required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == 'stock':
            return stock(args)
        if args.command == 'inspect':
            parsed = module(args.listing.read_text(encoding='utf-8'))
            print(json.dumps({'store_words': parsed.store_args[4:8], 'canonical_module': parsed.lines}, indent=2))
            return 0
        mapping = tuple(x if x == 'live' else int(x) for x in args.mapping.split(','))
        result = compare(args.shipping.read_text(encoding='utf-8'), args.observer.read_text(encoding='utf-8'),
                         mapping, args.witness_definition, allow_terminal_rgb_bitcasts=args.terminal_rgb_bitcasts)
        print(json.dumps(asdict(result), indent=2))
        return {'STRUCTURAL_MATCH': 0, 'MISMATCH': 1, 'INCONCLUSIVE': 2}[result.status]
    except (Unsupported, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(json.dumps({'status': 'INCONCLUSIVE', 'reason': str(exc)}, indent=2))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
