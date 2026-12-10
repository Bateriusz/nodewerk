import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import nw20_player_assets as assets
import nw20_film_assembly as film


def test_source_titles_cover_original_intervals_and_have_visible_inbox_masks():
    timeline=json.loads((ROOT/film.TIMELINE).read_bytes())
    layers=json.loads((ROOT/"productions/nw20/title-layers.json").read_bytes())["layers"]
    assert len(layers)==len(timeline["overlays"])==8
    for layer,cue in zip(layers,timeline["overlays"],strict=True):
        assert (layer["id"],layer["start"],layer["end"])==(cue["store"],cue["startTick"],cue["endTick"])
        (x,y,w,h),pixels=assets.title_pixels(layer)
        assert 0<=x<x+w<=1920 and 0<=y<y+h<=1080
        assert len(pixels)==w*h and max(pixels)>200 and min(pixels)==0
    assert assets.title_pixels(layers[0])[0]==(58,703,768,192)
