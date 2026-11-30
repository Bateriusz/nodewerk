"""Independent authored lights/particles and half-open cue windows on presentation time."""
from dataclasses import dataclass
from bisect import bisect_right
from operator import itemgetter
import nw13_particles as particles

def merge(intervals):
    result=[]
    for a,b in sorted(intervals):
        if result and a<=result[-1][1]:result[-1]=(result[-1][0],max(b,result[-1][1]))
        else:result.append((a,b))
    return tuple(result)

def window(cue,duration,scene,timing):
    if not isinstance(cue,str) or cue not in scene.cue_ids or type(duration) is not int or not 0<duration<2**32:
        raise ValueError("effect lane requires a known cue and positive uint32 duration_ticks")
    return tuple((t,min(scene.duration_ticks+1,t+duration)) for t in timing.cue_onsets(cue))

def flash_lanes(scene,settings,timing):
    """Yield each authored light, cue identity and its presentation windows."""
    entries=settings.get("flashes",[])
    if not isinstance(entries,list):raise ValueError("flashes must be an ordered list")
    if settings.get("flash"):entries=[settings["flash"],*entries]
    for lane in entries:
        if not isinstance(lane,dict) or lane.get("light") not in scene.lights:raise ValueError("invalid flash light")
        spans=window(lane.get("cue"),lane.get("duration_ticks"),scene,timing)
        yield lane["light"],lane["cue"],spans


def flashes(scene,settings,timing):
    windows={};onsets=set()
    for light,cue,spans in flash_lanes(scene,settings,timing):
        windows.setdefault(light,[]).extend(spans);onsets.update(a for a,_ in spans)
    return {k:merge(v) for k,v in windows.items()},tuple(sorted(onsets))


@dataclass(frozen=True)
class Batch:
    items:tuple
    @property
    def count(self):return sum(e.count for e in self.items)

def lanes(value):
    return value.items if isinstance(value,Batch) else (() if value is None else (value,))

def read(scene,settings,timing):
    spec=settings.get("particles",{})
    entries=spec.get("emitters",[])
    if not isinstance(entries,list):raise ValueError("particles.emitters requires a list")
    if "emitter" in spec:entries=[spec["emitter"],*entries]
    items=[];enabled={}
    for entry in entries:
        e=particles.compile_emitter(entry)
        if e.id in enabled:raise ValueError(f"duplicate emitter {e.id}")
        if e.material not in scene.materials:raise ValueError(f"unknown emitter material: {e.material}")
        if e.origin_track and any(not scene.contains_point(k.value) for k in e.origin_track.keys):
            raise ValueError(f"emitter {e.id} exceeds scene bounds")
        gate=entry.get("active_cue")
        if gate is not None and (not isinstance(gate,dict) or set(gate)!={"cue","duration_ticks"}):
            raise ValueError(f"emitter {e.id} active_cue requires cue and duration_ticks")
        enabled[e.id]=None if gate is None else merge(window(gate["cue"],gate["duration_ticks"],scene,timing))
        items.append(e)
    lights,_=flashes(scene,settings,timing)
    return (None if not items else items[0] if len(items)==1 else Batch(tuple(items))),enabled,lights

def active(spans,tick):
    if spans is None:return True
    i=bisect_right(spans,tick,key=itemgetter(0))-1
    return i>=0 and tick<spans[i][1]

def peak(lanes):
    """Highest simultaneous weight. End/start at the same tick don't overlap."""
    fixed=0;changes={}
    for weight,spans in lanes:
        if spans is None:fixed+=weight;continue
        for a,b in spans:
            changes[a]=changes.get(a,0)+weight;changes[b]=changes.get(b,0)-weight
    highest=now=fixed
    for _,delta in sorted(changes.items()):
        now+=delta;highest=max(highest,now)
    return highest

def emitter_schedule(emitters, enabled, available_bytes):
    """Choose a checkable CPU-built presentation-time index or bounded scan.

    Count membership bytes before constructing any expanded lists. Dense
    rapidly changing lanes can therefore use the cheaper-in-storage scan,
    whose real eligibility tests are charged by dispatch admission.
    """
    events={0:[]};direct=sum(1+len(enabled[e.id] or ()).bit_length() for e in emitters)
    for i,e in enumerate(emitters):
        spans=enabled[e.id]
        if spans is None:
            events[0].append((i,True))
        else:
            for a,b in spans:
                events.setdefault(a,[]).append((i,True))
                events.setdefault(b,[]).append((i,False))
    ticks=sorted(events); total=active=peak=0
    for t in ticks:
        active+=sum(1 if on else -1 for _,on in events[t])
        total+=active;peak=max(peak,active)
    needed=12*len(ticks)+4*total
    probes=(len(ticks)-1).bit_length()+1+peak
    if probes>=direct or needed>available_bytes:
        return (),(),direct
    rows=[];ids=[];live=set()
    for t in ticks:
        for i,on in events[t]:
            if on:live.add(i)
            else:live.remove(i)
        rows.append((t,len(ids),len(live)))
        ids.extend(sorted(live)) # additive blending in authored order
    return tuple(rows),tuple(ids),probes
