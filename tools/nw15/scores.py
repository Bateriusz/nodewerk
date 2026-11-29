"""Original NWAS v2 arrangements. Pitches are concert Hz; times are seconds/ticks."""
from model import HZ, tick


def patch(id, wave, gain, pan, cutoff, a, d, s, r, seed=0):
    return {"id": id, "waveform": wave, "gain": gain, "pan": pan, "seed": seed,
            "envelope": {"attack_ticks": tick(a), "decay_ticks": tick(d), "sustain": s, "release_ticks": tick(r)},
            "filter": {"type": "one_pole_lowpass", "cutoff_hz": cutoff}}


def hz(note):
    return round(440_000 * 2 ** ((note - 69) / 12))


def note(name, time, length, midi, inst, velocity=.8):
    return {"id": name, "tick": tick(time), "duration": tick(length), "frequency_millihz": hz(midi),
            "instrument": inst, "velocity": velocity}


def automation(bus, values):
    return {"bus": bus, "keys": [{"tick": tick(t), "value": v} for t, v in values]}


def track(id, bus, notes):
    return {"id": id, "bus": bus, "notes": notes}


def voices(id, inst, events):
    return [note(f"{id}.{i:02}", *e[:3], inst, e[3] if len(e) == 4 else .78) for i,e in enumerate(events)]


def soundtrack(code, seconds, actions):
    if code == "latchkey":
        instruments = [
            patch("dusk-cello", "triangle", .16, -.18, 540, 1.05,.64,.56,1.18),
            patch("tape-brass", "saw", .108,.27,1180,.42,1.35,.42,1.8),
            patch("balcony-bell", "sine", .24,-.39,3000,.031,.8,.30,.70),
            patch("floor-tom", "sine", .41,.05,130,.006,.12,.03,.09),
            patch("ship-air", "noise", .20,-.44,175,.8,2,.25,.9, 361),
            patch("hotel-vent", "noise", .105,.22,520,1.2,.4,.50,1.3, 853),
            patch("hall-current", "triangle", .072,.2,260,2,.8,.45,1.1),
            patch("transit-swell", "saw", .37,.27,1900,.28,1.1,.29,.47),
            patch("breach-shell", "noise", .65,-.20,720,.004,.25,.10,.27, 1603),
            patch("boot-sole", "noise", .42,-.18,280,.008,.08,.045,.15, 1609),
            patch("arc-sidearm", "saw", .33,.44,3800,.009,.16,.07,.21),
            patch("disruptor-body", "square", .47,.06,730,.015,.22,.18,.30),
            patch("temporal-wash", "noise", .16,-.27,980,.43,1.0,.25,1.4, 971),
            patch("fall-contact", "noise", .45,.15,365,.012,.19,.08,.32, 579),
            patch("title-chime", "triangle", .37,0,1800,.045,.8,.12,1.1),
        ]
        bass = ((0,13,38),(13,11,36),(24,10,34),(34,12,31),(46,10,33),(56,10,37),(66,7.85,38))
        harmony = ((1.5,11,57),(13.5,10,55),(24.2,9.6,53),(34.5,11.25,58),(46.3,9.3,57),(56.1,9.7,61),(66.1,7.7,62))
        motif = ((2,1.8,69),(5.1,2,72),(8.0,2.7,74),(15.5,2,67),(18.4,2.8,69),
                 (26.3,1.7,65),(28.65,1.3,69),(31.5,2.5,72),(36.2,1.5,74),(40.5,4.3,77),
                 (48.5,3.1,72),(52.2,2.8,69),(57.75,1.3,73),(61,2.9,70),(68.25,5.1,69))
        drum = (11.9,20.4,27.1,29.8,31.5,33.2,46.3,52.7,54.4,57.3,61.6,65.9)
        music_mix = [(0,.50),(5,.78),(11,.74),(13,.58),(24,.74),(31,.86),(37.5,.87),(39,.57),
                     (42,.45),(45,.56),(50,.69),(56,.89),(58,.57),(59,.81),(64,.54),(66,.80),(72,.75),(74,0)]
        ambient = [
            note("orbital-pressure", .2,10.1,38,"ship-air",.75),
            note("guest-room-vent",9,18.5,44,"hotel-vent",.70),
            note("hall-electricity",30,32,50,"hall-current",.62),
        ]
    elif code == "umbra":
        instruments = [
            patch("pulse-core", "triangle", .185,-.11,470,.20,1.2,.54,.91),
            patch("bowed-alloy", "saw", .120,.32,1350,.57,1.05,.40,1.07),
            patch("radiant-key", "sine", .265,-.33,3300,.026,.58,.36,.64),
            patch("vacuum-taiko", "triangle", .44,.02,160,.006,.16,.020,.12),
            patch("field-ether", "noise", .16,.28,250,.8,1.45,.27,1.51, 112),
            patch("lead-thruster", "saw", .32,-.52,330,.17,.54,.46,.33),
            patch("pursuit-turbine", "square", .20,.54,570,.32,.39,.55,.42),
            patch("white-lance", "saw", .31,.51,3500,.006,.12,.075,.19),
            patch("amber-lance", "triangle", .44,-.47,4200,.012,.16,.12,.12),
            patch("nickel-spall", "noise", .57,.17,1960,.004,.23,.077,.28, 607),
            patch("basalt-contact", "noise", .63,-.41,390,.008,.31,.19,.28, 809),
            patch("fracture-thump", "sine", .57,-.07,180,.004,.73,.07,.47),
            patch("fragment-rain", "noise", .55,.45,1330,.11,.83,.18,.74, 947),
            patch("relay-halo", "triangle", .34,0,1700,.17,.96,.19,1.45),
        ]
        bass = ((0,12,35),(12,8,33),(20,8,38),(28,10,40),(38,10,36),(48,10,38),(58,8,30),(66,9.9,35))
        harmony = ((1.4,10,54),(12.2,7.5,56),(20.15,7.5,57),(28.35,9,59),(38.4,9,55),(48.25,9,62),(58.4,7,57),(66.3,9.5,59))
        motif = ((1.4,1.9,71),(3.65,1.7,66),(6.7,2.5,69),(13.8,2.8,76),(17,1.75,73),
                 (21.3,1.45,69),(23,1.4,74),(26,1.8,78),(30,1.4,76),(33.25,2.1,79),
                 (40,1.8,76),(42.5,2.8,81),(49,2.1,74),(55.4,2.6,78),(62,2.6,73),(69,6.7,71))
        drum = (11.3,16.8,20,22.5,25,27.5,31.25,35,43,48.65,51.4)
        music_mix = [(0,.49),(4,.72),(12,.82),(20,.87),(25,.96),(30,.74),(33,.82),
                     (38,.91),(43,.70),(44.25,.56),(45,.96),(50,.78),(55,.96),(62,.73),(66,.84),(74,.68),(76,0)]
        ambient = [note("ore-field",.3,13.0,40,"field-ether",.80),
                   note("debris-bed",41,12.1,42,"field-ether",.73)]
    else:
        raise ValueError(code)

    action_notes = [note(id, t, length, midi, inst, velocity) for id,t,length,midi,inst,velocity in actions]
    docs = {"format":"nw13.instrument-sequence","version":2,"tick_rate_hz":HZ,"duration_ticks":tick(seconds),
            "instruments":instruments,
            "tracks":[track("music.foundation","music",voices("bass",instruments[0]["id"],bass)),
                      track("music.harmonics","music",voices("harmony",instruments[1]["id"],harmony)),
                      track("music.signal","music",voices("motif",instruments[2]["id"],motif)),
                      track("music.drums","music",voices("drum",instruments[3]["id"],[(t,.36,39,.76 if i%3 else .92) for i,t in enumerate(drum)])),
                      track("effect.ambience","effect",ambient),track("effect.actions","effect",action_notes)],
            "automation":[automation("music",[(t,round(g*(1.27 if code=="latchkey" else 1.21),3)) for t,g in music_mix]),automation("effect",[(t,round(g*(1.12 if code=="latchkey" else .96),3)) for t,g in ((0,.82),(12,.94),(34,.87),(48,1.),(61,.88),(seconds,0.))])],
            "budget":{"max_voices":12,"max_memory_bytes":65536}}
    return docs
