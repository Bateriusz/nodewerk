"""Umbra Relay. Original freighter/interceptor and spatial ore-field choreography."""
from model import *


def stretched(r, dims):
    return scale(ball(r), *dims)


def shifted(*parts):
    return join(*(move(s, *p) for s,p in parts))


def stone(seed, skew=1, refined=True):
    core=cut(stretched(1,(1.14,.72,.91)), move(turn(box(.69,.42,.49),"z",25),-.97,.62,-.31))
    core=join(core,move(stretched(.65,(.91,.95,1.16)),.59,-.24,.31*skew),
              move(stretched(.52,(.83,.69,.95)),-.42,.23,-.34*skew),softness=.09)
    if not refined:
        return core
    # A single low-amplitude deterministic signed field changes silhouette and normals,
    # not merely surface paint. A second rock family uses independent seeds and cuts.
    return shape("displace",core,seed=seed,amplitude=.075,frequency=3.2)


def compose(refined=True):
    w=World("Umbra Relay",76)
    bone=w.material("ivory-copper-ceramic",(.57,.45,.32),roughness=.37,metallic=.41)
    fin=w.material("raw-copper-vanes",(.56,.24,.10),roughness=.41,metallic=.68)
    blue=w.material("canopy-glazed-oil",(.031,.17,.24),roughness=.17,metallic=.38,emission=(.006,.036,.07))
    ink=w.material("interceptor-blued-titanium",(.095,.145,.23),roughness=.34,metallic=.69)
    edge=w.material("pursuit-polished-steel",(.31,.36,.43),roughness=.33,metallic=.66)
    flux=w.material("plasma-azure",(.13,.62,.84),emission=(.14,.83,1.42))
    ruby=w.material("pursuer-turbine",(.92,.21,.11),emission=(1.25,.24,.09))
    rock=w.material("silicate-umber",(.31,.204,.143),roughness=.91)
    nickel=w.material("fragment-magnetite",(.19,.22,.243),roughness=.88,metallic=.11)
    pale=w.material("variegated-lunar-silicate",(.39,.36,.29),roughness=.92)
    nova=w.material("hot-debris-core",(.96,.54,.18),emission=(1.77,.74,.18))
    starlight=w.material("parallax-stars",(.42,.53,.68),emission=(.51,.63,.81))
    lettering=w.material("relay-titles",(.68,.84,.84),emission=(.52,.72,.79))
    w.lamp("sun-rake",(-28,33,-42),(1,.81,.57),3600,184)
    w.lamp("ore-bounce",(34,11,43),(.37,.65,1),2200,167)
    w.lamp("rupture-white",(1.7,.85,18),(1,.65,.32),34,13)

    lead_pos=points((0,(-.15,1.17,-34.0)),(10,(.4,1.00,-23.4)),(19,(.40,1.12,-13.1)),
                     (23,(2.05,1.19,-8)),(26,(-.50,.92,-5)),(30,(-1.42,1.17,.45)),
                     (35,(.20,1.31,6.09)),(40,(-.72,1.18,12.8)),(43,(-.73,.80,16.5)),
                     (46,(-3.14,1.55,21.5)),(51,(-2.90,1.09,30.3)),(58,(1.28,1.45,42)),
                     (64,(.62,1.25,52)),(69,(.12,1.26,60)))
    lead_roll=points((0,(0,0,0)),(14,(-4,9,-11)),(23,(-4,-13,-31)),(27,(10,12,41)),
                      (32,(-9,16,-8)),(40,(-7,-5,16)),(44,(-13,-20,46)),(48,(8,-3,24)),
                      (54,(-3,13,-32)),(61,(1,-8,7)),(69,(0,0,0)))
    keel=join(stretched(1,(.57,.36,1.40)),
              move(stretched(.66,(.56,.32,1.0)),0,-.18,-.28),
              move(turn(box(.62,.081,.60),"y",24),.59,-.14,-.42),
              move(turn(box(.62,.081,.60),"y",-24),-.59,-.14,-.42),softness=.077)
    if refined:
        keel=cut(keel,move(box(.114,.081,.57),0,-.32,.30))
    w.add("silver_gannet_keel",bone,keel,motion=lead_pos,spin=lead_roll)
    w.add("silver_gannet_canopy",blue,stretched(.38,(.79,.54,1.08)),(0,.325,.32),parent="silver_gannet_keel")
    plates=shifted((turn(box(.53,.052,.27),"y",16),(.62,-.035,-.45)),
                   (turn(box(.53,.052,.27),"y",-16),(-.62,-.035,-.45)),
                   (repeated(box(.047,.066,.18),(5,1,1),(.16,1,1)),(0,.02,-.98)),
                   (turn(cylinder(.158,.22),"x",90),(.43,-.04,-1.12)),
                   (turn(cylinder(.158,.22),"x",90),(-.43,-.04,-1.12)),
                   (box(.078,.078,.18),(0,-.23,1.09)))
    w.add("silver_gannet_radiators_and_emitter",fin,plates,parent="silver_gannet_keel")
    w.add("silver_gannet_propulsion",flux,shifted(
        (stretched(.122,(.87,.77,2.32)),(.43,-.04,-1.46)),
        (stretched(.122,(.87,.77,2.32)),(-.43,-.04,-1.46)),
        (ball(.042),(0,-.23,1.29))),parent="silver_gannet_keel",
        scale_keys=points((0,(1,1,1)),(22,(1,1,1.24)),(37,(1,1,1)),(46,(1,1,1.12)),(68,(1,1,.94))))

    pursuit_pos=points((0,(-2.0,1.08,-40)),(10,(-1.7,1.0,-33.6)),(19,(-1.32,1.32,-19.5)),
                         (23,(.84,.91,-14.7)),(26,(-.96,1.20,-10.3)),(30,(-.80,1.05,-5.51)),
                         (35,(.18,1.22,1.78)),(40,(-.15,1.67,8.3)),(43,(.25,1.23,12.4)),
                         (46,(1.96,2.51,16.7)),(50,(.88,4.42,15.7)),(55,(-3.74,4.9,12.2)),
                         (61,(-7.92,3.99,11.4)))
    pursuit_roll=points((0,(3,-10,4)),(19,(-9,8,-15)),(25,(8,-9,28)),
                          (33,(0,6,-13)),(43,(-14,3,15)),(47,(-27,30,-53)),(55,(18,112,32)))
    frame=join(stretched(1,(.38,.29,1.13)),move(stretched(.68,(.37,.83,.94)),0,-.05,-.29),
               move(turn(box(.070,.21,.66),"x",-18),-.65,0,-.33),
               move(turn(box(.070,.21,.66),"x",-18),.65,0,-.33),softness=.060)
    if refined:
        frame=cut(frame,move(ball(.27),0,.04,1.12))
    w.add("black_kite_fuselage",ink,frame,motion=pursuit_pos,spin=pursuit_roll)
    w.add("black_kite_cockpit",blue,stretched(.27,(.59,1.09,1.04)),(0,.212,.19),parent="black_kite_fuselage")
    w.add("black_kite_lift_vanes",edge,shifted(
        (turn(box(.37,.037,.45),"z",-32),(-.39,-.21,-.36)),
        (turn(box(.37,.037,.45),"z",32),(.39,-.21,-.36)),
        (turn(cylinder(.113,.42),"x",90),(0,-.31,.11)),
        (turn(ring(.17,.034),"x",90),(0,.015,-1.06)),
        (repeated(box(.021,.05,.18),(6,1,1),(.095,1,1)),(0,.10,-.57))),parent="black_kite_fuselage")
    w.add("black_kite_magnetoplasma",ruby,shifted(
        (stretched(.18,(.82,.82,2.0)),(0,.02,-1.29)),
        (stretched(.052,(1,1,1.4)),(0,-.30,.57))),parent="black_kite_fuselage")

    variants=[("field_spall",rock,stone(771,1,refined),(-5.9,1.86,-30.6),(2.0,1.88,2.74),(7,27,14)),
              ("field_ochre",pale,stone(121,-1,False),(6.03,4.6,-23.8),(2.83,2.75,2.64),(32,45,26)),
              ("field_basalt",nickel,stone(627,1,False),(-5.53,-2.7,-17.6),(2.13,2.65,1.75),(42,7,52))]
    for id,mat,geo,loc,size,turns in variants:
        w.add(id,mat,geo,loc,size=size,rotation=turns)
    for id,recipe,mat,pos,size,rot in [
        ("near_razor","field_spall",nickel,(3.55,1.63,-9.1),(1.5,2.24,1.41),(25,-29,7)),
        ("ore_seam","field_ochre",pale,(-3.60,2.9,-4.1),(1.21,2.13,1.59),(49,14,-31)),
        ("impact_shelf","field_basalt",rock,(3.21,1.35,2.1),(1.03,.83,.93),(72,-43,8)),
        ("violet_rim","field_ochre",rock,(5.62,-.83,8.3),(2.23,1.19,2.19),(17,52,8)),
        ("left_ridge","field_basalt",nickel,(-5.05,3.62,13.3),(2.92,1.8,2.38),(33,20,45)),
        ("escape_boulder","field_basalt",pale,(4.14,2.82,27.1),(2.61,2.49,2.13),(28,-23,60)),
        ("far_parallax","field_ochre",nickel,(10.1,-2.55,50),(3.68,2.75,4.04),(15,8,76)),
        ("exit_shadow","field_basalt",rock,(-6.6,1.90,46),(2.66,1.13,2.23),(-27,-63,9)),
    ]:
        w.add(id,mat,recipe,pos,size=size,rotation=rot)

    # From one intact body to four independently moving silhouettes, with pieces
    # already contiguous before the swap. This is authored fracture, not simulation.
    origin=(1.45,1.42,18.40)
    hide=(85,-20,34)
    w.add("ore_moon_intact",rock,"field_spall",origin,size=(2.30,1.45,2.56),rotation=(16,24,-27),
          motion=[(0,origin,"step"),(44.40,hide,"step")])
    for i,(recipe,mat,at,out,size,rot) in enumerate([
        ("field_basalt",nickel,(.45,1.37,17.34),(-4.29,3.45,23.9),(.95,.80,1.12),(92,41,36)),
        ("field_ochre",rock,(2.51,1.56,19.04),(5.84,4.84,24.5),(.85,.81,1.02),(49,-76,62)),
        ("field_spall",pale,(.90,.52,18.68),(-2.02,-1.73,23.07),(.76,.72,.83),(77,53,-48)),
        ("field_basalt",nickel,(1.94,2.53,18.45),(2.08,6.45,20.30),(.60,.52,.58),(17,184,37)),
    ]):
        m=[(0,hide,"step"),(44.4,at,"step"),(48.4,out,"smoothstep"),(55,(out[0]*1.34,out[1]*1.28,out[2]+3.0),"linear")]
        w.add(f"ore_fragment_{i+1}",mat,recipe,hide,size=size,motion=m,
              spin=points((0,(0,0,0)),(44.4,(12+9*i,13,-17)),(51,rot),(58,(rot[0]*1.33,rot[1]*1.2,rot[2]))))

    # Three emitter/impact colors are staged on world-space beam lines and
    # the visual impact is authored at their contact positions.
    beam = turn(capsule(.036,1.18),"x",90)
    w.add("pursuit_laser_line",ruby,beam,hide, motion=[
        (0,hide,"step"),(25.10,(-1.01,1.08,-8.5),"step"),(25.31,(-.47,1.08,-5.90),"linear"),
        (25.48,hide,"step"),(31.20,(.76,1.20,-2.35),"step"),(31.36,(2.18,1.31,.93),"linear"),(31.48,hide,"step"),
        (43.89,(.56,1.28,13.8),"step"),(44.40,(1.22,1.28,17.1),"linear"),(44.47,hide,"step")],
        spin=points((0,(0,-10,0)),(25,(0,18,0)),(31,(0,36,0)),(42,(0,11,0))))
    w.add("gannet_defense_line",flux,beam,hide,motion=[
        (0,hide,"step"),(34.25,(-.23,1.12,5.9),"step"),(34.50,(-1.86,1.23,8.40),"linear"),(34.66,hide,"step"),
        (50.30,(-1.38,1.24,30.50),"step"),(50.53,(-1.74,2.55,27.3),"linear"),(50.63,hide,"step")],
        spin=points((0,(0,0,0)),(34,(0,-31,0)),(50,(14,171,0))))
    blast = join(ball(.63),turn(ring(.91,.060),"x",83),turn(ring(.51,.045),"z",27)) if refined else ball(.67)
    w.add("molten_impact",nova,blast,hide,motion=[
        (0,hide,"step"),(31.38,(2.92,1.44,1.97),"step"),(31.72,hide,"step"),
        (34.51,(-2.91,1.37,9.58),"step"),(34.87,hide,"step"),
        (44.40,(1.30,1.33,18.49),"step"),(45.55,hide,"step")],
        scale_keys=points((0,(.25,.25,.25)),(31.38,(.27,.27,.30)),(31.71,(.77,.59,.79)),
                          (34.50,(.20,.22,.30)),(34.85,(.67,.46,.65)),
                          (44.4,(.34,.33,.31)),(44.98,(1.91,1.55,1.82)),(45.5,(3.2,2.64,3.15))))

    w.add("relay_arch",fin,turn(ring(2.27,.12),"x",90),(.17,1.2,62.9))
    w.add("relay_arch_current",flux,turn(ring(2.21,.026),"x",90),(.17,1.2,62.82))
    w.add("relay_fields",starlight,shifted(*[(ball(r),p) for r,p in (
        (.08,(-5,3,2)),(.07,(-8,8,11)),(.05,(7,6,8)),(.09,(9,-3,7)),(.05,(6,9,12)),
        (.07,(-12,4,18)),(.07,(11,1,14)),(.068,(-3,11,19)),(.09,(1,-5,2)),(.04,(3,8,3)),
    )]),(0,3,57))
    w.add("umbra_lettering",lettering,stencil("UMBRA",.229),(-55,3,3))
    w.add("umbra_title_frame",flux,shifted((box(1.71,.012,.017),(0,-.44,0)),(box(1.2,.011,.017),(0,.40,0)),
                    (box(.02,.08,.019),(-1.78,-.35,0)),(box(.02,.08,.019),(1.78,-.35,0))),(-55,3,3))

    w.shots=[
        camera("vein_and_freighter",0,10,(5.9,4.6,-39.0),(-.28,1.2,-33),
            eyes=points((0,(5.9,4.6,-39.0)),(10,(4.8,3.0,-27.2))),
            targets=points((0,(-.29,1.2,-33.5)),(10,(.1,1.1,-23.8))),fov=44),
        camera("interceptor_reveal",10,19,(-4.3,1.7,-29.6),(-1.7,1.0,-33.6),
            eyes=points((10,(-4.3,1.7,-29.6)),(19,(-3.7,1.91,-16.0))),
            targets=points((10,(-1.7,1.0,-33.6)),(19,(-1.32,1.32,-19.5))),fov=44),
        camera("knife_edge_bank",19,30,(4.8,3.3,-16.5),(.60,1.20,-12.7),
            eyes=points((19,(4.8,3.3,-16.5)),(24,(6.0,1.7,-1.9)),(30,(3.9,2.5,4.1))),
            targets=points((19,(.44,1.2,-13.0)),(24,(.94,1.1,-6.85)),(30,(-.84,1.15,.0))),fov=54),
        camera("fire_marks_ore",30,40,(-5.6,3.8,-1.0),(.67,1.36,2.20),
            eyes=points((30,(-5.6,3.8,-1)),(40,(-4.45,2.8,9.55))),
            targets=points((30,(.48,1.22,.60)),(33,(.85,1.67,2.61)),(40,(-.28,1.24,12.10))),fov=57),
        camera("the_fracture",40,49,(-5.7,3.1,19.4),(1.07,1.38,17.3),
            eyes=points((40,(-5.7,3.1,19.4)),(44,(-5.19,2.87,20.91)),(49,(-4.25,3.72,22.81))),
            targets=points((40,(-.18,1.24,13.78)),(44,(1.0,1.57,18.21)),(49,(1.31,2.27,21.63))),fov=61),
        camera("break_on_shards",49,59,(-5.1,2.4,34.4),(-2.20,1.03,28),
            eyes=points((49,(-5.1,2.4,33.8)),(59,(3.7,3.02,46.4))),
            targets=points((49,(-2.72,1.22,27.3)),(55,(-.13,1.25,38)),(59,(1.02,1.45,44.2))),fov=53),
        camera("signal_reaches_relay",59,69,(5.5,3.6,48.2),(.28,1.27,52.10),
            eyes=points((59,(5.5,3.6,48.2)),(69,(4.3,2.59,57.4))),
            targets=points((59,(.28,1.27,52.10)),(66,(.31,1.28,59.2)),(69,(.16,1.26,62.93))),fov=55),
        camera("umbra_end",69,76,(-55,3,7.55),(-55,3,3),
            eyes=points((69,(-55,3,8.1)),(76,(-55,3,7.12))),fov=47),
    ]
    actions=[
        ("gannet-intro-thrust",2.75,4.1,36,"lead-thruster",.82),
        ("kite-lock-thrust",13.1,4.7,45,"pursuit-turbine",.80),
        ("gannet-bank-swell",21.31,2.28,42,"lead-thruster",.77),
        ("first-laser",25.10,.46,77,"white-lance",.85),
        ("shelf-laser",31.20,.44,83,"white-lance",.95),
        ("shelf-contact",31.38,.60,48,"nickel-spall",.85),
        ("return-laser",34.25,.37,81,"amber-lance",.89),
        ("basalt-contact",34.51,.66,42,"basalt-contact",.97),
        ("kite-surge",39.85,2.64,48,"pursuit-turbine",.84),
        ("fracture-laser",43.89,.45,87,"white-lance",.92),
        ("major-fracture",44.40,1.42,29,"fracture-thump",.95),
        ("expanding-fragments",44.54,2.73,58,"fragment-rain",.90),
        ("evasive-acceleration",45.66,3.47,43,"lead-thruster",.92),
        ("debris-spark",50.30,.52,79,"amber-lance",.77),
        ("relay-resolve",65.5,4.68,71,"relay-halo",.76),
        ("end-halo",69,4.85,78,"relay-halo",.83),
    ]
    w.cues=[{"id":id,"tick":tick(t),"kind":"action","policy":"one-shot"} for id,t,*_ in actions]
    return w,actions,{id:id for id,*_ in actions}
