"""Umbra Relay. Original freighter/interceptor and spatial ore-field choreography."""
from model import *


def stretched(r, dims):
    return scale(ball(r), *dims)


def shifted(*parts):
    return join(*(move(s, *p) for s,p in parts))


def chamfered(x, y, z, bevel):
    """Octagonal steel plate in its local XY cross section."""
    from math import sqrt
    return shape("intersection", box(x,y,z),
        turn(box((x+y-bevel)/sqrt(2),(x+y-bevel)/sqrt(2),z),"z",45))


def duct(radius, length, wall):
    """Axial steel shroud; the visible opening is not painted onto a disc."""
    housing=chamfered(radius,radius,length,wall)
    return cut(housing,turn(cylinder(radius-wall,length+wall),"x",90))


def hull_detail(w, *, gannet, kite, fin, ink, edge, panel, steel, carbon,
                glow, ruby, ice, ceramic, oxide):
    # All parts ride the established flight parents. Keep the two craft
    # immediately distinguishable in silhouette, including against a backlight.
    w.add("gannet_sill_and_load_frame",carbon,shifted(
        (chamfered(.49,.12,.87,.075),(0,-.25,-.12)),
        (chamfered(.24,.09,.43,.045),(.77,-.23,-.33)),
        (chamfered(.24,.09,.43,.045),(-.77,-.23,-.33))),parent=gannet)
    w.add("gannet_top_service_panels",panel,shifted(
        (chamfered(.34,.024,.28,.046),(0,.278,-.32)),
        (chamfered(.25,.023,.20,.031),(0,.304,-.70)),
        (chamfered(.22,.017,.24,.036),(0,.228,.84)),
        (turn(chamfered(.17,.032,.29,.034),"y",20),(.61,.035,-.44)),
        (turn(chamfered(.17,.032,.29,.034),"y",-20),(-.61,.035,-.44))),parent=gannet)
    w.add("gannet_side_cargo_shells",ceramic,shifted(
        (chamfered(.22,.19,.52,.085),(.72,-.12,-.49)),
        (chamfered(.22,.19,.52,.085),(-.72,-.12,-.49))),parent=gannet)
    w.add("gannet_cargo_runners",steel,shifted(
        (chamfered(.24,.036,.52,.025),(.72,-.29,-.47)),
        (chamfered(.24,.036,.52,.025),(-.72,-.29,-.47)),
        (chamfered(.13,.027,.29,.028),(0,-.22,.81))),parent=gannet)
    w.add("gannet_cargo_latches",oxide,shifted(
        (repeated(box(.028,.028,.03),(1,1,3),(1,1,.29)),(.94,-.054,-.52)),
        (repeated(box(.028,.028,.03),(1,1,3),(1,1,.29)),(-.94,-.054,-.52)),
        (box(.06,.018,.105),(0,.252,.82))),parent=gannet)
    w.add("gannet_upper_intake_gaps",carbon,shifted(
        (turn(chamfered(.11,.014,.21,.03),"y",19),(.404,.196,-.43)),
        (turn(chamfered(.11,.014,.21,.03),"y",-19),(-.404,.196,-.43)),
        (chamfered(.04,.012,.22,.006),(0,.273,-.34))),parent=gannet)
    w.add("gannet_heat_exchanger_fins",steel,shifted(
        (repeated(box(.115,.029,.015),(1,1,5),(1,1,.077)),(.48,.171,-.48)),
        (repeated(box(.115,.029,.015),(1,1,5),(1,1,.077)),(-.48,.171,-.48)),
        (repeated(box(.09,.022,.031),(1,1,4),(1,1,.092)),(0,.255,-.67))),parent=gannet)
    w.add("gannet_thrust_bells",steel,shifted(
        (duct(.185,.146,.039),(.43,-.04,-1.23)),
        (duct(.185,.146,.039),(-.43,-.04,-1.23))),parent=gannet)
    w.add("gannet_bell_rims",oxide,shifted(
        (turn(ring(.148,.021),"x",90),(.43,-.04,-1.37)),
        (turn(ring(.148,.021),"x",90),(-.43,-.04,-1.37))),parent=gannet)
    w.add("gannet_spine_pipe",fin,shifted(
        (turn(capsule(.036,.23),"x",90),(-.26,.27,-.63)),
        (turn(capsule(.035,.18),"x",90),(.29,.259,-.70))),parent=gannet)
    w.add("gannet_canopy_frame",steel,shifted(
        (turn(ring(.185,.014),"z",12),(0,.341,.34)),
        (chamfered(.008,.012,.19,.004),(0,.508,.32)),
        (turn(chamfered(.016,.016,.171,.005),"y",17),(.127,.458,.37)),
        (turn(chamfered(.016,.016,.171,.005),"y",-17),(-.127,.458,.37))),parent=gannet)
    w.add("gannet_navigation_markers",ice,shifted(
        (box(.032,.016,.041),(.92,-.021,-.085)),(box(.034,.016,.040),(-.92,-.021,-.085)),
        (box(.023,.011,.036),(0,.258,.99))),parent=gannet)
    w.add("gannet_registry_bands",oxide,shifted(
        (turn(box(.126,.012,.035),"y",-19),(-.70,.049,-.34)),
        (turn(box(.126,.012,.018),"y",-19),(-.72,.049,-.43)),
        (turn(box(.07,.012,.014),"y",18),(.71,.049,-.34))),parent=gannet)

    # Kite: one central thrust bell, raked dark cowl and split underslung
    # stabilizers. Hot edges are local; the hull itself is not emissive.
    w.add("kite_lower_structural_spine",carbon,shifted(
        (chamfered(.22,.115,.70,.043),(0,-.21,.06)),
        (chamfered(.12,.19,.31,.043),(0,-.23,-.70))),parent=kite)
    w.add("kite_cowl_cheeks",steel,shifted(
        (turn(chamfered(.105,.13,.59,.041),"y",12),(.32,.048,.12)),
        (turn(chamfered(.105,.13,.59,.041),"y",-12),(-.32,.048,.12))),parent=kite)
    w.add("kite_intake_voids",carbon,shifted(
        (duct(.125,.206,.038),(.39,.047,.55)),
        (duct(.125,.206,.038),(-.39,.047,.55))),parent=kite)
    w.add("kite_vent_coils",oxide,shifted(
        (repeated(box(.075,.019,.016),(1,1,5),(1,1,.069)),(.38,.107,.40)),
        (repeated(box(.075,.019,.016),(1,1,5),(1,1,.069)),(-.38,.107,.40)),
        (repeated(box(.12,.014,.015),(1,1,6),(1,1,.075)),(0,.262,-.60))),parent=kite)
    w.add("kite_belly_vector_vanes",ink,shifted(
        (turn(chamfered(.094,.16,.51,.061),"z",-31),(.49,-.25,-.38)),
        (turn(chamfered(.094,.16,.51,.061),"z",31),(-.49,-.25,-.38)),
        (turn(chamfered(.05,.16,.21,.035),"x",23),(.22,.11,-.81))),parent=kite)
    w.add("kite_dorsal_keel",edge,shifted(
        (turn(chamfered(.044,.27,.39,.042),"x",-32),(0,.28,-.55)),
        (turn(chamfered(.037,.16,.21,.028),"x",-37),(0,.42,-.75))),parent=kite)
    w.add("kite_ablative_tiles",panel,shifted(
        (turn(chamfered(.08,.017,.24,.028),"z",38),(.26,.256,-.11)),
        (turn(chamfered(.08,.017,.24,.028),"z",-38),(-.26,.256,-.11))),
        parent=kite)
    w.add("kite_engine_throat",steel,duct(.244,.166,.054),(0,.02,-1.13),parent=kite)
    w.add("kite_coil_copper_baffle",oxide,shifted(
        (turn(ring(.201,.024),"x",90),(0,.02,-1.30)),
        (turn(ring(.149,.027),"x",90),(0,-.325,.612))),parent=kite)
    w.add("kite_cockpit_ridge",carbon,shifted(
        (turn(chamfered(.030,.035,.15,.017),"x",-17),(0,.432,.27)),
        (turn(chamfered(.12,.021,.022,.017),"x",20),(0,.397,.38))),parent=kite)
    w.add("kite_status_pips",ruby,shifted(
        (box(.028,.022,.028),(.64,.01,-.33)),(box(.028,.022,.028),(-.64,.01,-.33)),
        (box(.025,.013,.04),(0,.535,-.73))),parent=kite)
    w.add("kite_sensor_apertures",glow,shifted(
        (ball(.021),(.367,.07,.738)),(ball(.019),(-.356,.07,.738))),parent=kite)


def relay_detail(w, steel, oxide, ceramic, amber, ice, location):
    w.add("relay_outer_pressure_ring",steel,turn(ring(2.42,.09),"x",90),location)
    w.add("relay_rear_baffle",oxide,move(turn(ring(2.10,.10),"x",90),0,0,.26),location)
    for i,angle in enumerate(range(0,360,45)):
        from math import cos,sin,radians
        a=radians(angle);x,y=round(cos(a),9),round(sin(a),9); mount=(location[0]+2.31*x,location[1]+2.31*y,location[2])
        w.add(f"relay_service_module_{i+1}",ceramic,"relay_service_module_1" if i else
            chamfered(.31,.17,.22,.08),mount,rotation=(0,0,angle))
        w.add(f"relay_service_lamp_{i+1}",ice if i%2 else amber,"relay_service_lamp_1" if i else
            box(.12,.031,.026),(mount[0],mount[1],mount[2]-.245),rotation=(0,0,angle))
    w.add("relay_support_anchor",steel,shifted(
        (chamfered(.20,.78,.28,.07),(-.96,-2.36,.18)),
        (chamfered(.35,.25,.49,.11),(-.96,-3.04,.18)),
        (chamfered(.24,.35,.21,.07),(1.05,2.15,.22)),
        (turn(chamfered(.045,.65,.045,.02),"z",27),(1.45,2.37,.20))),location)
    w.add("relay_link_terracotta",oxide,shifted(
        (turn(chamfered(.053,.62,.06,.021),"z",24),(1.70,2.4,.15)),
        (box(.25,.038,.079),(-.95,-3.32,.211))),location)


def deep_field(w, stone_umber, stone_iron, stone_ash, ice, amber):
    # Few true spheres are in actual near/middle space; far stars are
    # deliberately small, untextured, and not a camera-locked billboard.
    from random import Random
    rng=Random(47196)
    for i in range(18):
        z=-39+5.25*i
        side=-1 if i%2 else 1
        x=side*rng.uniform(3.9,12.0)
        y=rng.choice((-1,1))*rng.uniform(1.05,5.9)
        size=rng.uniform(.18,.70)
        variant=i%3
        w.add(f"shepherd_spall_{i+1:02}",
            (stone_iron,stone_ash,stone_umber)[variant],
            ("field_spall","field_ochre","field_basalt")[variant],
            (x,y,z),size=(size,size*rng.uniform(.50,1.07),size*rng.uniform(.63,1.16)),
            rotation=(rng.randint(2,79),rng.randint(0,137),rng.randint(0,95)))
    # Place small far fields in independent world cells to keep the runtime
    # broad phase spatially selective. Foreground rocks still occlude them.
    for i,(cz,cx,cy) in enumerate(((-42,-15,1),(-13,15,2),(18,15,2),(49,-19,7),(84,5,4))):
        for band,mat in enumerate((ice,amber)):
            dots=[]
            for _ in range(8):
                r=rng.uniform(.023,.056)
                dots.append((ball(r),(rng.uniform(-13,13),rng.uniform(-9,9),rng.uniform(-8,8))))
            w.add(f"deep_field_{i}_{band}",mat,shifted(*dots),(cx,cy,cz))


def stone(seed, skew=1, refined=True):
    core=cut(stretched(1,(1.14,.72,.91)), move(turn(box(.69,.42,.49),"z",25),-.97,.62,-.31))
    core=join(core,move(stretched(.65,(.91,.95,1.16)),.59,-.24,.31*skew),
              move(stretched(.52,(.83,.69,.95)),-.42,.23,-.34*skew),softness=.09)
    if not refined:
        return core
    # A single low-amplitude deterministic signed field changes silhouette and normals,
    # not merely surface paint. A second rock family uses independent seeds and cuts.
    # Independent cleavage directions make silhouette and highlights read
    # as a mineral body, not rounded gravel with a paint tint.
    core=cut(core,move(turn(box(.63,.75,.53),"y",(-1 if skew<0 else 1)*27),.97,.30,-.60))
    core=cut(core,move(turn(box(.55,.35,.62),"z",24),-.49,-.59,.41))
    return shape("displace",core,seed=seed,amplitude=.083,frequency=4.5)


def compose(refined=True):
    w=World("Umbra Relay",76)
    bone=w.material("ivory-copper-ceramic",(.48,.43,.35),roughness=.49,metallic=.28)
    fin=w.material("raw-copper-vanes",(.56,.24,.10),roughness=.41,metallic=.68)
    blue=w.material("canopy-glazed-oil",(.031,.17,.24),roughness=.17,metallic=.38,emission=(.006,.036,.07))
    ink=w.material("interceptor-blued-titanium",(.095,.145,.23),roughness=.34,metallic=.69)
    edge=w.material("pursuit-polished-steel",(.31,.36,.43),roughness=.33,metallic=.66)
    flux=w.material("plasma-azure",(.10,.36,.53),emission=(.09,.45,.79))
    ruby=w.material("pursuer-turbine",(.82,.25,.13),emission=(1.06,.24,.08))
    rock=w.material("silicate-umber",(.31,.204,.143),roughness=.91)
    nickel=w.material("fragment-magnetite",(.19,.22,.243),roughness=.88,metallic=.11)
    pale=w.material("variegated-lunar-silicate",(.39,.36,.29),roughness=.92)
    nova=w.material("hot-debris-core",(.84,.46,.17),emission=(1.12,.47,.12))
    starlight=w.material("parallax-stars",(.42,.53,.68),emission=(.51,.63,.81))
    lettering=w.material("relay-titles",(.68,.84,.84),emission=(.52,.72,.79))
    ceramic=w.material("ash-cream-ablative-plating",(.57,.53,.45),roughness=.54,metallic=.18)
    panel=w.material("recessed-ceramic-panel",(.27,.29,.28),roughness=.49,metallic=.31)
    steel=w.material("machined-grey-titanium",(.31,.33,.32),roughness=.31,metallic=.71)
    carbon=w.material("dark-cold-carbon-core",(.046,.060,.072),roughness=.61,metallic=.24)
    oxide=w.material("oxide-red-registry-and-insulation",(.34,.12,.07),roughness=.66,metallic=.28)
    ice=w.material("small-cold-navigation-light",(.39,.57,.65),emission=(.26,.60,.82))
    amber=w.material("small-amber-navigation-light",(.61,.47,.29),emission=(.96,.47,.14))
    w.lamp("sun-rake",(-28,33,-42),(1,.81,.57),3600,184)
    w.lamp("ore-bounce",(34,11,43),(.51,.68,1),1450,167)
    w.lamp("rupture-white",(1.7,.85,18),(1,.65,.32),44,13)
    w.lamp("early-ore-edge",(6.3,4.1,-28.3),(.64,.81,1),62,18)
    w.lamp("kite-window-rim",(3.3,5.2,-23.7),(.91,.73,.60),54,14)
    w.lamp("split-face-rebound",(-3.2,5.2,17.4),(.77,.85,1),54,16)
    w.lamp("relay-docking-practicals",(1.9,3.8,60.9),(.59,.82,1),48,13)

    lead_pos=points((0,(-.15,1.17,-34.0)),(10,(.4,1.00,-23.4)),(19,(.40,1.12,-13.1)),
                     (23,(2.05,1.19,-8)),(26,(-.50,.92,-5)),(30,(-1.42,1.17,.45)),
                     (35,(.20,1.31,6.09)),(40,(-.72,1.18,12.8)),(43,(-.73,.80,16.5)),
                     (46,(-3.14,1.55,21.5)),(51,(-2.90,1.09,30.3)),(58,(1.28,1.45,42)),
                     (64,(.62,1.25,52)),(68.39,(.12,1.26,63.2)),(69,(.16,1.25,66)))
    lead_roll=points((0,(0,0,0)),(14,(-4,9,-11)),(23,(-4,-13,-31)),(27,(10,12,41)),
                      (32,(-9,16,-8)),(40,(-7,-5,16)),(44,(-13,-20,46)),(48,(8,-3,24)),
                      (54,(-3,13,-32)),(61,(1,-8,7)),(69,(0,0,0)))
    keel=join(stretched(1,(.57,.36,1.40)),
              move(stretched(.66,(.56,.32,1.0)),0,-.18,-.28),
              move(turn(box(.62,.081,.60),"y",24),.59,-.14,-.42),
              move(turn(box(.62,.081,.60),"y",-24),-.59,-.14,-.42),softness=.077)
    if refined:
        keel=cut(keel,move(box(.114,.081,.57),0,-.32,.30))
    if refined:
        # Keep the freighter's original scale and emitter geometry, replace
        # its pill silhouette with a load-carrying spine and chamfered nose.
        keel=join(chamfered(.51,.257,.87,.155),
            move(stretched(.59,(.75,.41,1.14)),0,-.027,.69),
            move(chamfered(.42,.123,.43,.104),0,-.19,-.74),
            move(turn(chamfered(.53,.073,.51,.068),"y",24),.57,-.15,-.45),
            move(turn(chamfered(.53,.073,.51,.068),"y",-24),-.57,-.15,-.45),
            softness=.033)
    w.add("silver_gannet_keel",bone,keel,motion=flight_curve(lead_pos),spin=flight_curve(lead_roll))
    w.add("silver_gannet_canopy",blue,stretched(.38,(.79,.54,1.08)),(0,.325,.32),parent="silver_gannet_keel")
    plates=shifted((turn(box(.53,.052,.27),"y",16),(.62,-.035,-.45)),
                   (turn(box(.53,.052,.27),"y",-16),(-.62,-.035,-.45)),
                   (repeated(box(.047,.066,.18),(5,1,1),(.16,1,1)),(0,.02,-.98)),
                   (turn(cylinder(.158,.22),"x",90),(.43,-.04,-1.12)),
                   (turn(cylinder(.158,.22),"x",90),(-.43,-.04,-1.12)),
                   (box(.078,.078,.18),(0,-.23,1.09)))
    w.add("silver_gannet_radiators_and_emitter",fin,plates,parent="silver_gannet_keel")
    w.add("silver_gannet_propulsion",flux,shifted(
        (stretched(.098,(.78,.74,2.11)),(.43,-.04,-1.45)),
        (stretched(.098,(.78,.74,2.11)),(-.43,-.04,-1.45)),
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
    if refined:
        # The pursuer has a narrower, split-nose attack posture with a
        # downward-stepped belly; it shares no geometry with the freighter.
        frame=join(chamfered(.30,.224,.80,.099),
            move(stretched(.47,(.55,.47,1.48)),0,-.03,.60),
            move(chamfered(.27,.20,.36,.078),0,.02,-.79),
            move(turn(chamfered(.074,.141,.56,.05),"y",11),.49,0,-.44),
            move(turn(chamfered(.074,.141,.56,.05),"y",-11),-.49,0,-.44),
            softness=.036)
        frame=cut(frame,move(box(.055,.078,.28),0,-.12,1.15))
    w.add("black_kite_fuselage",ink,frame,motion=flight_curve(pursuit_pos),spin=flight_curve(pursuit_roll))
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

    if refined:
        hull_detail(w,gannet="silver_gannet_keel",kite="black_kite_fuselage",
                    fin=fin,ink=ink,edge=edge,panel=panel,steel=steel,carbon=carbon,
                    glow=ice,ruby=ruby,ice=ice,ceramic=ceramic,oxide=oxide)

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

    if refined:
        deep_field(w,rock,nickel,pale,starlight,amber)

    # From one intact body to four independently moving silhouettes, with pieces
    # already contiguous before the swap. This is authored fracture, not simulation.
    origin=(1.45,1.42,18.40)
    hide=(85,-20,34)
    w.add("ore_moon_intact",rock,"field_spall",origin,size=(2.30,1.45,2.56),rotation=(16,24,-27),
          motion=[(0,origin,"step"),(44.40,hide,"step")])
    for i,(recipe,mat,peak,out,size,rot) in enumerate([
        ("field_basalt",nickel,(.45,1.37,17.34),(-4.29,3.45,23.9),(.95,.80,1.12),(92,41,36)),
        ("field_ochre",rock,(2.51,1.56,19.04),(5.84,4.84,24.5),(.85,.81,1.02),(49,-76,62)),
        ("field_spall",pale,(.90,.52,18.68),(-2.02,-1.73,23.07),(.76,.72,.83),(77,53,-48)),
        ("field_basalt",nickel,(1.94,2.53,18.45),(2.08,6.45,20.30),(.60,.52,.58),(17,184,37)),
    ]):
        m=[(0,hide,"step"),(44.4,peak,"step"),(48.4,out,"smoothstep"),(55,(out[0]*1.34,out[1]*1.28,out[2]+3.0),"linear")]
        w.add(f"ore_fragment_{i+1}",mat,recipe,hide,size=size,motion=m,
              spin=points((0,(0,0,0)),(44.4,(12+9*i,13,-17)),(51,rot),(58,(rot[0]*1.33,rot[1]*1.2,rot[2]))))

    w.add("relay_arch",fin,turn(ring(2.27,.12),"x",90),(.17,1.2,62.9))
    w.add("relay_arch_current",flux,turn(ring(2.21,.026),"x",90),(.17,1.2,62.82))
    if refined:
        relay_detail(w,steel,oxide,ceramic,amber,ice,(.17,1.2,62.9))
    w.add("relay_fields",starlight,shifted(*[(ball(r),p) for r,p in (
        (.08,(-5,3,2)),(.07,(-8,8,11)),(.05,(7,6,8)),(.09,(9,-3,7)),(.05,(6,9,12)),
        (.07,(-12,4,18)),(.07,(11,1,14)),(.068,(-3,11,19)),(.09,(1,-5,2)),(.04,(3,8,3)),
        (.10,(-21,-6,-68)),(.11,(-17,10,-70)),(.09,(10,-9,-88)),(.07,(12,12,-85)),
        (.13,(-23,9,-97)),(.11,(-18,-5,-100)),(.09,(7,11,-41)),(.10,(-15,-5,-39)),
    )]),(0,3,57))
    w.add("umbra_lettering",lettering,stencil("UMBRA",.229),(-55,3,3))
    w.add("umbra_title_frame",flux,shifted((box(1.71,.012,.017),(0,-.44,0)),(box(1.2,.011,.017),(0,.40,0)),
                    (box(.02,.08,.019),(-1.78,-.35,0)),(box(.02,.08,.019),(1.78,-.35,0))),(-55,3,3))

    w.shots=[
        camera("vein_and_freighter",0,10,(5.9,4.6,-39.0),(-.28,1.2,-33),
            eyes=flight_curve(points((0,(5.9,4.6,-39.0)),(5,(3.27,2.02,-32.3)),(10,(2.75,1.82,-26.9)))),
            targets=flight_curve(points((0,(-.29,1.2,-33.5)),(5,(.17,1.02,-29.4)),(10,(.1,1.1,-23.8)))),
            fov=44),
        camera("interceptor_reveal",10,19,(1.63,2.03,-29.9),(-1.7,1.0,-33.6),
            eyes=flight_curve(points((10,(1.63,2.03,-29.9)),(14.5,(.63,2.0,-22.92)),(19,(1.31,2.18,-16.1)))),
            targets=flight_curve(points((10,(-1.7,1.0,-33.6)),(14.5,(-1.53,1.14,-26.23)),(19,(-1.32,1.32,-19.5)))),
            fov=39),
        camera("knife_edge_bank",19,30,(4.8,3.3,-16.5),(.60,1.20,-12.7),
            eyes=points((19,(4.8,3.3,-16.5)),(24,(6.0,1.7,-1.9)),(30,(3.9,2.5,4.1))),
            targets=points((19,(.44,1.2,-13.0)),(24,(.94,1.1,-6.85)),(30,(-.84,1.15,.0))),fov=54),
        camera("fire_marks_ore",30,40,(-5.6,3.8,-1.0),(.67,1.36,2.20),
            eyes=points((30,(-5.6,3.8,-1)),(40,(-4.45,2.8,9.55))),
            targets=points((30,(.48,1.22,.60)),(33,(.85,1.67,2.61)),(40,(-.28,1.24,12.10))),fov=57),
        camera("the_fracture",40,49,(-5.7,3.1,19.4),(1.07,1.38,17.3),
            eyes=flight_curve(points((40,(-5.7,3.1,19.4)),(44,(-4.64,3.14,16.75)),(49,(-4.25,3.72,22.81)))),
            targets=flight_curve(points((40,(-.18,1.24,13.78)),(44,(1.0,1.57,18.21)),(49,(1.31,2.27,21.63)))),fov=58),
        camera("break_on_shards",49,59,(-5.1,2.4,34.4),(-2.20,1.03,28),
            eyes=points((49,(-5.1,2.4,33.8)),(59,(3.7,3.02,46.4))),
            targets=points((49,(-2.72,1.22,27.3)),(55,(-.13,1.25,38)),(59,(1.02,1.45,44.2))),fov=53),
        camera("signal_reaches_relay",59,69,(4.0,3.0,40.75),(.9,1.35,44.6),
            eyes=flight_curve(points((59,(4.0,3.0,40.75)),(66,(2.43,2.27,53.42)),(69,(2.94,2.22,59.42)))),
            targets=flight_curve(points((59,(.9,1.35,44.6)),(66,(.29,1.38,57.4)),(69,(.17,1.26,63.6)))),fov=48),
        camera("umbra_end",69,76,(-55,3,7.55),(-55,3,3),
            eyes=points((69,(-55,3,8.1)),(76,(-55,3,7.12))),fov=47),
    ]
    # Do not place effects in screen space. Evaluate actual nested poses and
    # intersect the public solid fields at the authored action samples.
    from nw13_scene import compile_scene
    scene=compile_scene(w.documents()[1])
    kite=lambda t:at(scene,"black_kite_magnetoplasma",t,(0,-.30,.612))
    gannet=lambda t:at(scene,"silver_gannet_propulsion",t,(0,-.23,1.328))
    near=at(scene,"silver_gannet_keel",25.30)
    missed=(near[0]+1.43,near[1]+.49,near[2]+.35)
    shelf=surface_contact(w,scene,"impact_shelf",31.38,kite(31.2))
    basalt=surface_contact(w,scene,"left_ridge",34.51,gannet(34.25))
    # The intact source persists on the impact sample, then swaps the next
    # sample; query it just before the deterministic boundary.
    fracture=surface_contact(w,scene,"ore_moon_intact",44.4-1/HZ,kite(43.89))
    spark=surface_contact(w,scene,"ore_fragment_1",50.55,gannet(50.3))
    w.anchors.update(shelf=shelf,basalt=basalt,fracture=fracture,spark=spark)
    add_beams(w,"pursuit_laser_line",ruby,hide,[
        (25.10,25.34,kite(25.10),missed),(31.20,31.38,kite(31.20),shelf),
        (43.89,44.40,kite(43.89),fracture)],half=1.13)
    add_beams(w,"gannet_defense_line",flux,hide,[
        (34.25,34.51,gannet(34.25),basalt),(50.30,50.55,gannet(50.30),spark)],half=1.13)
    if refined:
        # Gaps in the heat front leave the solid cleavage silhouettes readable.
        # This is bounded emissive debris, not a simulated shock/volume.
        scrape=cut(turn(ring(.83,.028),"x",83),move(box(.56,.60,.59),-.42,.05,0))
        scrape=cut(scrape,move(box(.65,.61,.41),.29,-.48,.06))
        chips=shifted(*[(stretched(.043,(1.7,.8,1)),v) for v in
                       ((-.37,.32,.50),(.23,-.52,.40),(.34,.37,-.59),(-.56,-.39,-.27),(.61,.32,.12))])
        blast=join(ball(.37),scrape,chips)
    else:
        blast=ball(.67)
    w.add("molten_impact",nova,blast,hide,motion=[
        (0,hide,"step"),(31.38,shelf,"step"),(31.72,hide,"step"),
        (34.51,basalt,"step"),(34.87,hide,"step"),
        (44.40,fracture,"step"),(45.55,hide,"step"),
        (50.55,spark,"step"),(50.72,hide,"step")],
        scale_keys=points((0,(.25,.25,.25)),(31.38,(.27,.27,.30)),(31.71,(.77,.59,.79)),
                          (34.50,(.20,.22,.30)),(34.85,(.67,.46,.65)),
                          (44.4,(.34,.33,.31)),(44.98,(1.91,1.55,1.82)),(50.54,(.26,.23,.30))))
    flash=next(light for light in w.lights if light["id"]=="rupture-white")
    origin=kite(43.89)
    flash["position"]=[round(c+.06*(a-c),6) for a,c in zip(origin,fracture,strict=True)]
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
        ("shard-contact",50.55,.49,51,"nickel-spall",.69),
        ("relay-resolve",65.5,4.68,71,"relay-halo",.76),
        ("end-halo",69,4.85,78,"relay-halo",.83),
    ]
    w.cues=[{"id":id,"tick":tick(t),"kind":"action","policy":"one-shot"} for id,t,*_ in actions]
    return w,actions,{id:id for id,*_ in actions}
