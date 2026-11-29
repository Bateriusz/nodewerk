"""Profile an existing Python proof CLI, without changing product/toolchain flags or subprocess output."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import time
from unittest.mock import patch

def main():
    script=Path(sys.argv[1]).resolve();sys.argv=sys.argv[1:];sys.path.insert(0,str(script.parent))
    out=Path(os.environ["RUNNER_TEMP"])/"ci-profile";out.mkdir(exist_ok=True)
    record=out/(script.stem+"-"+str(os.getpid())+".jsonl");original=subprocess.run
    def traced(*args,**kwargs):
        command=kwargs.get("args",args[0] if args else ())
        name=Path(str(command[0])).stem.lower() if isinstance(command,(list,tuple)) and command else "external"
        if name=="cmake":name="cmake-build-link" if "--build" in command else "cmake-configure"
        if "--film-capture" in command:name="warp-readback"
        start=time.monotonic()
        try:return original(*args,**kwargs)
        finally:
            with record.open("a",encoding="utf-8") as f:print(json.dumps({"stage":name,"seconds":round(time.monotonic()-start,4)}),file=f)
    with patch.object(subprocess,"run",traced):runpy.run_path(str(script),run_name="__main__")
if __name__=="__main__":main()
