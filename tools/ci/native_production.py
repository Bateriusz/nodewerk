"""Export selected actual production, including independent builds and native oracle crops."""
import argparse
import os
from pathlib import Path
import shutil
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import nw13_physical_film as handoff
import nw13_physical_inspection as inspection

def main():
    p=argparse.ArgumentParser(); p.add_argument("profile",choices=["inspection","native"])
    p.add_argument("--template",type=Path,required=True);p.add_argument("--dxc",type=Path,required=True); p.add_argument("--revision",required=True)
    args=p.parse_args();repo=Path.cwd()
    source="fixtures/nw14/hotel_corridor.production.json" if args.profile=="native" else "fixtures/nw13/hotel_corridor.inspection.production.json"
    out=repo/"build"/("film-"+args.profile)
    inspection.build(repo,Path(source),out,args.template,args.dxc,args.revision)
    record=handoff.json_object((out/handoff.INSPECTION_INPUT).read_bytes())
    if not record["arms"] or record["revision"]!=args.revision:raise ValueError("missing exact independent production")
    if args.profile=="native":
        player=out/handoff.ARMS["common"]/handoff.PLAYER
        if handoff.sha(player)!=handoff.hash_value(record["arms"]["common"]["executable_sha256"]): raise ValueError("native Common handoff hash mismatch")
        dest=repo/"build/current-production";dest.mkdir()
        shutil.copy2(player,dest/"nodewerk-player.exe");shutil.copy2(out/handoff.INSPECTION_INPUT,dest/"build.json")
if __name__=="__main__":main()
