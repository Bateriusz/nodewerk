"""Broad contract pass, one collection/execution, explicit platform skips, auditable node inventory."""
from __future__ import annotations
import fnmatch
import json
from pathlib import Path
import sys
import pytest

ROOT=Path(__file__).resolve().parents[2]
def check_collection(nodes, rules, required=()):
    if not nodes or len(nodes)!=len(set(nodes)):
        raise ValueError("empty or duplicate pytest collection")
    missing = set(required) - set(nodes)
    if missing: raise ValueError(f"missing reviewed test nodes: {sorted(missing)[:8]}")
    owners={}
    for node in nodes:
        names=[r["name"] for r in rules["families"] if any(fnmatch.fnmatchcase(node.split("::")[0],p) for p in r["patterns"])]
        if len(names)!=1:raise ValueError(f"{node}: expected exactly one functional owner, found {names}")
        owners[node]=names[0]
    if set(owners.values())!={r["name"] for r in rules["families"]}: raise ValueError("required portable test family missing")
    return owners

class Audit:
    def __init__(self,allowed):
        self.nodes={};self.skips={};self.allowed=allowed;self.completed=set()
    def pytest_collection_finish(self,session):
        self.nodes=check_collection([x.nodeid for x in session.items],json.loads((ROOT/'ci/test-ownership.v1.json').read_text()), (ROOT/"ci/required-portable-nodes.txt").read_text().splitlines())
    def pytest_runtest_logreport(self,report):
        if report.when=="teardown":self.completed.add(report.nodeid)
        if report.skipped:
            reason=str(report.longrepr[2] if isinstance(report.longrepr,tuple) else report.longrepr)
            self.skips[report.nodeid]=reason
    def verify(self):
        if set(self.nodes)!=self.completed: raise ValueError("test collection differs from executed nodes")
        for n,reason in self.skips.items():
            if self.allowed.get(n) != reason.removeprefix("Skipped: "):
                raise ValueError(f"unexpected skip: {n}: {reason}")
def main():
    output=ROOT/'build/ci-portable';output.mkdir(parents=True,exist_ok=True)
    audit=Audit(json.loads((ROOT/'ci/portable-platform-skips.json').read_text()))
    rc=pytest.main(['-q','--durations=25','-rs','--junitxml='+str(output/'junit.xml')],plugins=[audit])
    (output/'collection.json').write_text(json.dumps({'owners':audit.nodes,'skips':audit.skips},indent=2)+'\n',encoding='utf-8')
    if rc:return int(rc)
    audit.verify();return 0
if __name__=="__main__":sys.exit(main())
