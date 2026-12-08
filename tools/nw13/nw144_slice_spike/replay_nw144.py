#!/usr/bin/env python3
"""Read-only replay of owner-supplied stock DXC evidence. No compiler/GPU/CI."""
from dataclasses import asdict
import argparse
import json
from pathlib import Path
import zipfile
from nw144_slice_spike import HEAD, BASE, FLAGS, STOCK_GRAPH, STOCK_GRAPH_BLOB, compare, require, sha_bytes, sha_file

ARMS = ('shipping', 'observer', 'negative_clip')


def replay(archive):
    with zipfile.ZipFile(archive) as z:
        names = {}
        for entry in z.infolist():
            name = entry.filename.replace('\\', '/')
            require(name not in names, 'duplicate evidence member: ' + name)
            names[name] = entry

        def read(name):
            require(name in names and not names[name].is_dir(), 'missing evidence: ' + name)
            require(names[name].file_size <= 2_000_000, 'oversized evidence member: ' + name)
            return z.read(names[name])

        original = read('stock/receipt.json')
        r = json.loads(original)
        require(r['head'] == HEAD and r['recorded_pr_base'] == BASE and
                r['fixture'] == STOCK_GRAPH and tuple(r['flags']) == FLAGS and
                r['dxc_version'] in ('1.8.2407.7','1.8.2407.12') and
                r['literal_source_identities'][STOCK_GRAPH]['blob'] == STOCK_GRAPH_BLOB,
                'unexpected stock evidence identity')
        require(set(r['arms']) == set(ARMS), 'unexpected evidence arms')
        texts = {}
        verified = {}
        for arm in ARMS:
            record = r['arms'][arm]
            for ext, key in [('hlsl', 'hlsl_file_sha256'), ('dxil', 'dxil_sha256'), ('ll', 'listing_sha256')]:
                content = read(f'stock/{arm}/shader.{ext}')
                digest = sha_bytes(content)
                require(digest == record[key], f'{arm}/{ext} differs from original receipt')
                verified[f'{arm}/shader.{ext}'] = digest
                if ext == 'dxil':
                    require(content[:4] == b'DXBC' and len(content) == record['dxil_bytes'], 'DXIL container receipt mismatch')
                if ext == 'll':
                    texts[arm] = content.decode('utf-8', errors='strict')
        s, o, n = [texts[name] for name in ARMS]
        tests = {
            'self': asdict(compare(s, s)),
            'strict_endpoint_without_opt_in': asdict(compare(s, o, (2,1,0,3))),
            'endpoint_explicit_terminal_bitcasts': asdict(compare(s, o, (2,1,0,3), allow_terminal_rgb_bitcasts=True)),
            'clip_negative': asdict(compare(s, n, (2,1,0,3), allow_terminal_rgb_bitcasts=True)),
        }
        passed = (tests['self']['status'] == 'STRUCTURAL_MATCH' and
                  tests['strict_endpoint_without_opt_in']['status'] == 'MISMATCH' and
                  tests['endpoint_explicit_terminal_bitcasts']['status'] == 'STRUCTURAL_MATCH' and
                  tests['clip_negative']['status'] == 'MISMATCH' and
                  r['arms']['negative_clip']['dxil_sha256'] != r['arms']['observer']['dxil_sha256'])
        return {'scope':'read-only comparison of owner-supplied stock listing evidence; no new compilation, GPU, chart or Stage 2 proof',
                'source_archive_sha256':sha_file(archive), 'original_receipt_sha256':sha_bytes(original),
                'original_outcome':r['outcome'], 'original_tests':r['tests'],
                'head':r['head'], 'tree':r['tree'], 'recorded_pr_base':r['recorded_pr_base'],
                'compiler_sha256':r['dxc_binary_sha256'], 'compiler_version':r['dxc_version'],
                'comparator_sha256':sha_file(Path(__file__).with_name('nw144_slice_spike.py')),
                'flags':r['flags'], 'verified_against_original_receipt':verified, 'tests':tests,
                'outcome':'STOCK_CALIBRATION_REPLAY_ONLY' if passed else 'BLOCKED'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('archive', type=Path)
    p.add_argument('--out', required=True, type=Path)
    args = p.parse_args()
    try:
        result = replay(args.archive)
    except Exception as exc:
        result = {'outcome':'BLOCKED', 'reason':f'{type(exc).__name__}: {exc}'}
    text = json.dumps(result, indent=2) + '\n'
    with args.out.open('x', encoding='utf-8') as f:
        f.write(text)
    print(text, end='')
    return 0 if result['outcome'] == 'STOCK_CALIBRATION_REPLAY_ONLY' else 2


if __name__ == '__main__':
    raise SystemExit(main())
