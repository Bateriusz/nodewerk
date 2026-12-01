"""Independently authored procedural arrangement after the CC BY-SA 3.0 reference.

Uses the ordinary shared NWAS graph score. No samples, external score/stems,
or reference asset are read. Frequencies were chosen around the measured
B-flat/third harmonic and upper motif registers of the actual mixed reference.
"""
from __future__ import annotations

from collections import defaultdict

from nw19.clock import DURATION, END_BEAT, RATE, at_beat, at_grid


def _patch(id, waveform, gain, cutoff, envelope, *, pan=0, seed=0):
    a,d,s,r=envelope
    return {"id":id, "waveform":waveform, "gain":gain, "pan":pan, "seed":seed,
            "filter":{"type":"one_pole_lowpass","cutoff_hz":cutoff},
            "envelope":{"attack_ticks":a,"decay_ticks":d,"sustain":s,"release_ticks":r}}


def _hz(note, cents=0):
    return round(440_000 * 2**((note-69+cents/100)/12))


PATCHES = (
    _patch("kick", "sine", .66, 420, (118, 1950, .39, 6700)),
    _patch("kick_attack", "triangle", .205, 1900, (25, 830, .08, 510)),
    _patch("kick_air", "noise", .055, 7210, (10,130,.05,480),seed=327),
    _patch("sub", "sine", .42, 400, (220,380,.76,1120)),
    _patch("sub_grain", "saw", .13, 1180, (310,500,.53,800),pan=-.08),
    _patch("hat_left", "noise", .16, 11020, (35,120,.05,1030),pan=-.58,seed=823),
    _patch("hat_right", "noise", .19, 18340, (47,166,.18,1310),pan=.59,seed=1777),
    _patch("rim", "triangle", .168, 3380, (69,380,.10,370),pan=-.15),
    _patch("rim_dust", "noise", .28, 6810, (53,420,.11,2350),pan=.16,seed=34021),
    _patch("low_tease", "triangle", .28, 730, (510,1560,.71,2500)),
    _patch("soft_glass", "sine", .133, 8400, (90,700,.41,3500),pan=.37),
    _patch("wire", "saw", .119, 3080, (153,430,.52,1320),pan=-.37),
    _patch("wire_answer", "triangle", .19, 9320, (350,880,.33,1610),pan=.37),
    _patch("room_tail", "triangle", .043, 3780, (695,2040,.23,9410),pan=-.43),
    _patch("pad_left", "triangle", .17, 1380, (3110,7130,.35,9250),pan=-.68),
    _patch("pad_right", "sine", .151, 1960, (3440,7200,.37,9200),pan=.66),
    _patch("riser_air", "noise", .082, 15500, (2430,2550,.58,5711),pan=.16,seed=442),
)
MOTIF = (77,72,73,77,82,77,73,72)  # contour around F5, C/C-sharp and B-flat
ANSWER = (70,75,77,80,77,75,73,72)
CAVE = ((34,46,53), (34,48,62), (34,46,53), (34,49,61), (34,46,65))
BUSES = {
    # control points, in exact authored beat time
    "thump": ((0,0),(31,0),(32,1),(220,1),(223,.9),(224,0),(311,0),(312,1),(471,1),(472,0),(504,0)),
    "floor": ((0,.0),(29,.12),(32,.66),(64,.61),(96,.74),(123,.71),(128,.91),
              (223,.9),(224,.19),(287,.23),(298,.21),(304,.0),(311,.0),(312,.91),
              (375,.86),(439,.91),(444,.35),(453,.72),(471,.79),(472,.02),(480,0),(504,0)),
    "percussion":((0,.02),(16,.21),(32,.79),(96,.83),(222,.83),(224,.16),(256,.08),(303,.16),
                  (312,.98),(440,.86),(471,.87),(472,.13),(488,0),(504,0)),
    "teaser": ((0,.38),(16,.72),(30,.83),(33,.25),(56,.15),(64,.28),(144,.30),
               (223,.17),(224,.32),(300,.58),(311,.79),(312,.32),(377,.26),(450,.27),
               (472,.59),(480,.33),(488,.13),(500,.010),(504,0)),
    "lead": ((0,.33),(12,.25),(31,.22),(32,.36),(64,.71),(127,.67),(128,.43),(191,.52),(222,.48),
             (224,.16),(290,.26),(304,.82),(312,.59),(375,.73),(440,.68),(471,.61),
             (472,.35),(488,.04),(500,.008),(504,0)),
    "space": ((0,.43),(22,.45),(32,.21),(224,.79),(274,.73),(304,.9),(311,.77),
              (312,.36),(472,.68),(480,.39),(488,.10),(500,.018),(504,0)),
    "riser": ((0,0),(297,0),(308,.65),(311,1),(312,0),(504,0)),
}
TRIMS = {"thump":1.42,"floor":1.63,"percussion":1.52,"teaser":1.68,
         "lead":1.54,"space":1.62,"riser":1.95}


def build():
    tracks=defaultdict(list)

    def note(track,bus,patch,grid,length,pitch,vel,*,delay=0,cents=0):
        at=at_grid(grid)+delay
        end=min(DURATION,at_grid(grid+length)+delay)
        if at>=DURATION or at<0 or at>=end:
            return
        notes=tracks[(track,bus)]
        notes.append({"id":f"{track}.{len(notes):04}", "tick":at,"duration":end-at,
                      "frequency_millihz":_hz(pitch,cents), "velocity":round(vel,3),"instrument":patch})

    for beat in range(END_BEAT):
        g=beat*16
        phase=beat%4
        driving=32 <= beat < 224 or 312 <= beat < 472
        if driving:
            accent=1-.08*(phase%2)+(.03 if beat%16==0 else 0)
            note("kick","thump","kick",g,6,32,accent)
            note("kick_transient","thump","kick_attack",g,2,46,.86*accent)
            note("kick_texture","thump","kick_air",g,1,69,.65*accent)
            for i,step in enumerate((5,9,13)):
                pitch=34+(12 if phase==3 and i==2 and beat%16==15 else 0)
                strength=(.76,.64,.73)[i] * (.92 if phase==1 else 1)
                note("syncopated_sub","floor","sub",g+step,3,pitch,strength,cents=-6)
                note("syncopated_bite","floor","sub_grain",g+step,3,pitch+12,strength*.75,cents=-8)
            note("off_hat","percussion","hat_right",g+8,3,111,.67)
            note("soft_hat","percussion","hat_left",g+12,1,104,.52)
            if phase in (1,3):
                note("rim_hit","percussion","rim",g,2,51,.74,delay=330)
                note("rim_noise","percussion","rim_dust",g,4,91,.59,delay=344)
            if phase==3 and beat%16 in (7,15):
                for i,step in enumerate((3,7,11,14)):
                    note("fill","percussion","hat_left" if i%2 else "hat_right",g+step,2,113,.57)
        if beat < 32 or 224 <= beat < 304 or 472 <= beat < 488:
            note("teaser","teaser","low_tease",g+(3 if phase==2 else 1),10,
                 46 if beat%8<7 else 53,.64+(phase==0)*.10,cents=-8)
        if beat < 224 or 312 <= beat < 472:
            if beat>=8 or phase==0:
                scale=ANSWER if beat%16>=8 and 64<=beat<128 else MOTIF
                index=beat%8
                event=g+(6 if phase%2 else 2)
                note("wire_theme","lead","wire",event,6,scale[index],.65,cents=-8)
                note("glass_theme","lead","wire_answer",event+4,5,scale[(index+3)%8],.44,cents=5)
                note("echo","space","room_tail",event+13,11,scale[index],.46,cents=2)
        if 224 <= beat < 304 and (beat-224)%4==0:
            chord=CAVE[((beat-224)//16)%len(CAVE)]
            for i,pitch in enumerate(chord):
                for patch,cents in (("pad_left",-9),("pad_right",6)):
                    note(patch,"space",patch,g+i*7,60-i*7,pitch+(12 if i==2 else 0),.64,cents=cents)
            note("droplet","teaser","soft_glass",g+29,20,77+((beat//4)%4)*2,.42)
        if 304 <= beat < 312:
            note("roll","riser","riser_air",g,15,91,(beat-300)/13)
            for i,pitch in enumerate((58,65,68,77)):
                patch="pad_left" if i%2 else "pad_right"
                note("pressure","riser",patch,g+i*2,15-i*2,pitch,.65+i*.07,cents=4-i*3)
            for i,step in enumerate((0,3,7,11,14)[0 if beat>=309 else 2:]):
                note("build_stabs","lead","wire_answer",g+step,3,(80,84,86,89,87)[i],.64+i*.12)
        if 472 <= beat < END_BEAT and phase%2==0:
            note("outro_glass","teaser","soft_glass",g,25,(70,72,68,70)[(beat//2)%4],.54)
            note("outro_space","space","room_tail",g+8,43,(58,60,56,58)[(beat//2)%4],.63)

    return {"format":"nw13.instrument-sequence","version":2,"tick_rate_hz":RATE,
            "duration_ticks":DURATION, "instruments":list(PATCHES),
            "tracks":[{"id":track,"bus":bus,"notes":notes} for (track,bus),notes in tracks.items()],
            "automation":[{"bus":bus,"keys":[{"tick":at_beat(b),"value":round(v*TRIMS[bus],3)} for b,v in curve]}
                          for bus,curve in BUSES.items()],
            "budget":{"max_voices":32,"max_memory_bytes":16*1024**2}}


if __name__ == "__main__":
    # Use the same entry point when editing an arrangement outside Studio.
    import json
    print(json.dumps(build(),indent=2,allow_nan=False))
