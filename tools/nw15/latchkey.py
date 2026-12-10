"""Latchkey Protocol. All shot geometry, staging, choreography and cue origins."""
from model import *


def shifted(parts):
    return join(*(move(s, *xyz) for s, xyz in parts))


def body(stature=1):
    return scale(join(move(scale(ball(.27), .82, 1.18, .55), 0, .24, 0),
                      move(scale(ball(.28), .75, .80, .59), 0, -.06, -.012),
                      move(box(.19,.055,.157), 0, -.028, .016), softness=.050),
                 1, stature, 1)


def head():
    # Smaller jaw, recessed temples, broad upper cranium, pinna and nose volumes.
    cranium = join(scale(ball(.128), .84, 1.20, .87),
                   move(scale(ball(.098), .95, .70, .86), 0, -.068, -.032),
                   move(scale(ball(.043), .50, .85, 1), 0, -.015, -.114), softness=.023)
    return join(cranium, move(ball(.030), .102,-.003,0),
                move(ball(.029),-.102,-.003,0))


def upper_arm(side):
    return join(move(capsule(.063,.128), 0,-.13,0),
                move(turn(capsule(.046,.118),"x",-19), 0,-.343,-.055),
                move(scale(ball(.052),.66,1.04,.72),.012*side,-.461,-.09),
                softness=.022)


def leg(side):
    return join(move(turn(capsule(.071,.193),"z",side*3), 0,-.238,0),
                move(turn(capsule(.055,.166),"z",side*-3),side*.01,-.599,.012),
                move(scale(ball(.082),.84,.65,1.67),side*.01,-.784,-.052),softness=.021)


def legs():
    return join(*(move(leg(k),k*.105,0,0) for k in (-1,1)))

def agent_limbs():
    return join(legs(), move(upper_arm(-1),-.239,.361,0),
                move(upper_arm(1),.239,.361,0))


def ferry_finish(w):
    # A cold, partly painted ceramic hull. Negative spaces between the heat
    # fins, seats of the thrusters and framing around the glazing accent depth
    # when the opening camera passes from three-quarter bow to broadside.
    tile = w.material("enamel-pearl", (.59,.57,.45), roughness=.32, metallic=.28)
    gasket = w.material("carbon-gasket", (.035,.045,.052), roughness=.74)
    glass = w.material("smoked-canopy", (.025,.11,.14), roughness=.16, metallic=.47)
    engine = w.material("ferry-afterglow", (.16,.38,.43), emission=(.27,.86,1.04))
    moon = w.material("cinder-moon", (.20,.25,.30), roughness=.98)
    ferry = "mothership_body"

    w.add("clamshell_turtleback",tile,join(
        move(scale(ball(1),2.02,.37,.71),.22,.44,.03),
        move(scale(ball(1),.68,.22,.59),-1.42,.51,0),softness=.05),parent=ferry)
    w.add("navigation_caisson",gasket,scale(ball(1),.86,.34,.52),
          (-1.71,.59,.016),parent=ferry,rotation=(0,-6,0))
    w.add("navigation_glass",glass,scale(ball(1),.82,.33,.50),
          (-1.72,.62,.018),parent=ferry,rotation=(0,-6,0))
    w.add("bridge_mullions","rib-alloy",shifted([
        (turn(scale(ring(.495,.021),1,.71,1),"z",90),(x,.62,0))
        for x in (-1.97,-1.68,-1.39)
    ]),parent=ferry)
    w.add("transit_waist_band",gasket,shifted([
        (box(1.63,.090,.061),(-.28,.14,z)) for z in (-1.066,1.066)
    ]),parent=ferry)
    # The glazing must project past the waist band; recessing it under the
    # carbon fascia made the portholes disappear from the actual shot.
    w.add("habitat_portlights","orbital-emission",shifted([
        (repeated(box(.090,.039,.025),(9,1,1),(.296,1,1)),(-.33,.152,z))
        for z in (-1.136,1.136)
    ]),parent=ferry)
    w.add("transfer_collar","rib-alloy",join(turn(ring(.220,.044),"x",90),
          move(turn(ring(.165,.021),"x",90),0,0,.063)),
          (-1.84,.045,1.06),parent=ferry)
    w.add("transfer_shutter","vented-carbon",turn(cylinder(.170,.068),"x",90),
          (-1.84,.045,1.045),parent=ferry)
    w.add("portside_facets",tile,shifted([
        (turn(box(.38,.09,.13),"z",-5),(x,-.12,1.06)) for x in (-1.46,-.64,.18,1.0)
    ]),parent=ferry)
    for side, z in (("near",.70),("far",-.70)):
        pod=w.add("drive_nacelle_"+side,gasket,
                  join(scale(ball(1),1.02,.30,.34),
                       move(turn(cylinder(.255,.36),"z",90),.43,0,0)),
                  (2.32,-.22,z),parent=ferry)
        w.add("drive_cowl_"+side,"ceramic-hull",join(
            move(turn(ring(.264,.047),"z",90),.64,0,0),
            move(turn(ring(.244,.032),"z",90),.77,0,0),
            move(scale(ball(1),.77,.16,.29),-.12,.17,0)),parent=pod)
        w.add("drive_core_"+side,engine,turn(cylinder(.20,.022),"z",90),
              (.79,0,0),parent=pod)
    w.add("ferry_heat_exchangers","vented-carbon",shifted([
        (repeated(turn(box(.029,.185,.33),"z",-21),(9,1,1),(.108,1,1)),(1.66,.47,z))
        for z in (-.44,.44)
    ]),parent=ferry)
    w.add("signal_mast","rib-alloy",join(capsule(.036,.26),
          move(turn(capsule(.025,.20),"z",30),.09,.21,0),
          move(scale(ball(.125),1,.31,.60),0,.31,0)),(1.09,.86,0),parent=ferry)
    # A raking terminator and a handful of bowl-shaped basins at different
    # latitudes sell distance better than a perfectly smooth unlit disk.
    moon_body = ball(6.2)
    for radius,xyz in ((1.38,(-4.84,2.38,3.98)),(.91,(-3.23,1.66,5.48)),
                       (.64,(-4.23,3.84,3.00)),(.75,(-5.71,.38,3.12))):
        moon_body=cut(moon_body,move(ball(radius),*xyz))
    w.add("eclipsed_satellite",moon,moon_body,(52,-7.8,-18.2))
    w.lamp("lunar-sunrise",(42,.7,-17.4),(.98,.78,.62),142,25)
    w.lamp("orbital-counterlight",(53,3.8,-1.8),(.95,.49,.25),32,13)


def suite_finish(w):
    # A single architectural language: stepped walnut pilasters, a scalloped
    # glass headboard, wine-coloured leather and a three-band brass reveal.
    # Details sit on the built surfaces, not on camera-facing cards.
    leather=w.material("cordovan-leather",(.21,.059,.044),roughness=.43,specular=.44)
    gold=w.material("worn-gilt",(.48,.30,.14),roughness=.38,metallic=.56)
    stone=w.material("travertine",(.56,.49,.40),roughness=.64)
    ink=w.material("midnight-enamel",(.041,.107,.116),roughness=.30,metallic=.20)
    weave=w.material("carpet-welt",(.43,.227,.14),roughness=.94)
    shade=w.material("pearl-glass",(.77,.63,.40),roughness=.41,emission=(.19,.13,.057))
    dark="smoked-walnut"

    # Partial reveal under each upholstered headboard panel catches the lamp.
    w.add("fan_headboard",leather,
          repeated(scale(ball(1),.147,.40,.093),(7,1,1),(.275,1,1)),(1.22,.95,-4.24))
    w.add("headboard_crown",gold,join(box(1.04,.023,.042),
          move(box(.98,.013,.050),0,-.055,0)),(1.22,1.37,-4.26))
    w.add("bedside_pedestal",stone,join(cylinder(.17,.032),
          move(cylinder(.072,.14),0,.16,0)),(2.62,.63,-3.96))
    w.add("bedside_shade",shade,cut(cylinder(.199,.14),cylinder(.177,.155)),
          (2.62,.94,-3.95))
    w.add("throw_bound_edge",weave,shifted([
        (box(.913,.011,.014),(1.22,.717,z)) for z in (-3.29,-3.22,-2.39)
    ]))
    w.add("console_table",dark,shifted([
        (box(.27,.042,.76),(2.68,.77,-1.18)),
        (box(.18,.36,.065),(2.69,.36,-1.74)),
        (box(.18,.36,.065),(2.69,.36,-.62)),
    ]))
    w.add("console_stone_top",stone,box(.305,.033,.79),(2.68,.839,-1.18))
    vase = join(move(scale(ball(.11),.91,1.34,.91),0,.10,0),
                move(cylinder(.052,.073),0,.217,0),softness=.016)
    w.add("console_ceramics",ink,join(vase,move(scale(vase,.74,.72,.74),0,0,-.24)),
          (2.73,.872,-1.17))
    # Shallow, faceted art behind the console. It reads from *both* of the
    # opposite room cameras and never narrows the physical corridor opening.
    w.add("suite_relief_ground",ink,box(.034,.49,.70),(2.945,1.63,-1.36))
    fans=[(turn(box(.020,.028,.52),"x",angle),(2.89,1.57,-1.35)) for angle in (-36,-18,0,18,36)]
    w.add("suite_radial_relief",gold,shifted(fans))
    w.add("suite_spandrel",dark,shifted([
        (box(1.05,.181,.045),(x,2.52,-.14)) for x in (-1.98,1.98)
    ]))
    # A pair of stepped pilasters and milk-glass sconces frame the kick.
    # Their lamps illuminate the latch and faces independently of the flash.
    for side in (-1,1):
        word="left" if side<0 else "right"
        x=side*1.52
        w.add("suite_reveal_"+word,dark,join(
              box(.156,1.21,.038),move(box(.225,.21,.038),0,-1.03,-.014),
              move(box(.225,.087,.042),0,1.18,-.014)),(x,1.31,-.133))
        w.add("suite_sconce_shell_"+word,gold,join(
              box(.106,.207,.048),move(box(.139,.033,.077),0,-.183,-.029)),
              (x,1.67,-.199))
        w.add("suite_glass_flutes_"+word,shade,
              repeated(capsule(.036,.122),(3,1,1),(.058,1,1)),(x,1.70,-.253))
    w.lamp("suite-portrait-key",(1.60,1.80,-.53),(.98,.73,.48),4.6,4.6)
    w.add("door_panel_overlay",ink,shifted([
        (box(.040,.792,.016),(x,1.063,-.070)) for x in (.184,1.395)
    ]+[(box(.57,.027,.014),(.79,y,-.040)) for y in (.32,1.79)]),parent="hinged_leaf")
    w.add("door_follower",gold,shifted([
        (box(.074,.130,.022),(1.36,1.03,-.079)),
        (box(.104,.025,.032),(1.31,1.047,-.119)),
        (box(.118,.043,.018),(.79,1.78,-.054)),
    ]),parent="hinged_leaf")
    for side in (-1,1):
        x=side*1.35
        shell=repeated(box(.046,.99,.063),(1,1,4),(1,1,1.54))
        w.add("hall_pilasters_"+("left" if side<0 else "right"),dark,shell,(x,1.0,4.0))
        w.add("hall_sconce_cups_"+("left" if side<0 else "right"),gold,repeated(
            join(move(box(.070,.16,.092),side*.014,0,0),
                 move(box(.092,.025,.110),0,-.145,0)),(1,1,4),(1,1,1.54)),
            (x-side*.012,1.65,4.0))
        w.add("hall_sconce_diffusers_"+("left" if side<0 else "right"),shade,
              repeated(scale(ball(1),.078,.174,.071),(1,1,4),(1,1,1.54)),
              (x-side*.085,1.69,4.0))
    w.add("fanlight_ribs",gold,repeated(join(box(1.38,.032,.05),
          move(turn(box(.27,.030,.05),"z",-32),-1.18,-.103,0),
          move(turn(box(.27,.030,.05),"z",32),1.18,-.103,0)),
          (1,1,4),(1,1,1.54)),(0,2.68,4.0))
    # A real recessed lift at the end of the escape, with a centre split.
    w.add("hall_lift_doors",ink,shifted([
        (box(.45,1.08,.04),(x,1.08,6.94)) for x in (-.467,.467)
    ]))
    w.add("hall_lift_fascia",gold,shifted([
        (box(.036,1.14,.043),(x,1.14,6.88)) for x in (-.94,.94)
    ]+[(box(.98,.033,.043),(0,2.25,6.88))]))
    w.add("runner_selvedge",weave,shifted([
        (box(.022,.007,3.37),(x,.004,3.38)) for x in (-1.04,-.96,.96,1.04)
    ]))
    w.add("runner_lozenges",weave,repeated(join(
        move(turn(box(.110,.005,.014),"y",37),-.085,0,0),
        move(turn(box(.110,.005,.014),"y",-37),.085,0,0)),(1,1,11),(1,1,.545)),(0,.006,3.43))
    w.lamp("bedside-pool",(2.40,1.13,-3.75),(1,.64,.36),3.7,5)
    w.lamp("lift-transom",(.17,2.36,6.73),(.91,.67,.40),6,5)
    w.lamp("hall-portrait",(-1.22,1.70,3.96),(.95,.68,.44),3,3.8)


def cast_finish(w):
    # The faces and tailoring are separate solids so the same scene lights
    # graze nose, eyelids, piping and cloth; no portrait textures/billboards.
    pupil=w.material("charcoal-iris",(.037,.042,.040),roughness=.38)
    eyes=w.material("sclera-pearl",(.68,.62,.49),roughness=.38,specular=.45)
    lips=w.material("lip-umber",(.35,.152,.113),roughness=.66)
    hair=w.material("umber-hair",(.086,.048,.032),roughness=.56)
    leather=w.material("graphite-kid",(.052,.060,.061),roughness=.39)
    shirt=w.material("woven-ecru",(.72,.65,.49),roughness=.91)
    seam="worn-gilt"

    heads=[
        ("courier","protagonist_head","warm-ochre-skin","vented-carbon"),
        ("porter","escape_agent_face","olive-skin",hair),
        ("clerk","hotel_agent_face","sepia-skin",pupil),
    ]
    for role,head_id,skin,coiffure in heads:
        # Iris and lid pairs are in a shallow V about the nasal bridge, not
        # printed on a plane tangent to the central tip of the nose.
        w.add(role+"_eyes",eyes,shifted([
            (turn(scale(ball(1),.027,.013,.012),"y",side*-21),
             (side*.049,.017,-.099)) for side in (-1,1)]),parent=head_id)
        w.add(role+"_irises",pupil,shifted([
            (scale(ball(1),.009,.010,.006),(side*.047,.017,-.110)) for side in (-1,1)]),
              parent=head_id)
        w.add(role+"_brows",coiffure,shifted([
            (turn(scale(ball(1),.032,.006,.010),"z",side*-10),
             (side*.048,.042,-.099)) for side in (-1,1)]),parent=head_id)
        w.add(role+"_mouth",lips,join(
            move(scale(ball(1),.036,.0065,.011),0,-.076,-.111),
            move(scale(ball(1),.028,.006,.009),0,-.084,-.110)),parent=head_id)
        w.add(role+"_neck",skin,join(
            move(scale(capsule(.065,.054),1,1,.94),0,-.177,.024),
            move(scale(ball(.058),.91,.73,.96),0,-.211,.020)),parent=head_id)
        if role=="courier":
            # Low swept chignon deliberately outside the occipital contour.
            w.add("courier_chignon",coiffure,join(
                move(scale(ball(1),.092,.075,.087),0,-.027,.123),
                move(turn(scale(ball(1),.043,.088,.055),"z",-17),-.083,.025,.048),
                move(turn(scale(ball(1),.037,.067,.053),"z",13),.089,.037,.036)),
                parent=head_id)
        else:
            crest=cut(move(scale(ball(1),.114,.105,.118),0,.072,.003),
                      move(turn(box(.138,.078,.115),"x",17),0,-.013,-.089))
            tuft=turn(scale(ball(1),.057,.029,.069),"z",-12 if role=="porter" else 14)
            w.add(role+"_sidepart",coiffure,join(crest,move(tuft,-.045,.133,-.047),
                  softness=.014),parent=head_id)

    for label,root,lapel in (("courier","protagonist_root","jade-trim"),
                             ("porter","escape_agent","midnight-enamel"),
                             ("clerk","hotel_agent","cordovan-leather")):
        w.add(label+"_yoke",lapel,shifted([
            (turn(scale(ball(1),.107,.073,.118),"z",side*-12),(side*.174,.364,-.006))
            for side in (-1,1)]),parent=root)
        w.add(label+"_collar",lapel,shifted([
            (turn(scale(ball(1),.043,.123,.040),"z",side*-26),(side*.064,.392,-.104))
            for side in (-1,1)]),parent=root)
        w.add(label+"_shirt",shirt,scale(ball(1),.079,.11,.034),(0,.414,-.104),parent=root)
        w.add(label+"_waist_closure",leather,
              scale(ring(.187,.024),1,.86,.84),(0,-.012,0),parent=root)
    w.add("courier_suit_piping",seam,shifted([
        (turn(capsule(.009,.106),"z",-16),(.041,.20,-.141)),
        (turn(capsule(.009,.063),"z",18),(.028,.039,-.149)),
        (box(.039,.023,.013),(.008,-.011,-.163))]),parent="protagonist_root")
    w.add("porters_pocketwatch",seam,join(
          move(box(.049,.009,.010),-.089,.225,-.138),
          move(turn(ring(.022,.006),"x",90),-.093,.181,-.145)),parent="escape_agent")
    for hand,rig,skin in (("courier_left","left_sleeve_and_hand","warm-ochre-skin"),
                          ("courier_right","right_sleeve_and_hand","warm-ochre-skin"),
                          ("porter_right","escape_agent_drawing_arm","olive-skin")):
        sign=-1 if hand=="courier_left" else 1
        w.add(hand+"_cuff",leather,turn(cylinder(.052,.033),"x",-17),
              (0,-.385,-.066),parent=rig)
        w.add(hand+"_glove",skin,join(
              move(scale(ball(1),.041,.062,.047),sign*.008,-.457,-.093),
              move(turn(capsule(.018,.030),"z",sign*18),-sign*.031,-.445,-.118),
              softness=.010),parent=rig)
    # Both props share the original registered local emitter tips. The visible
    # housings wrap (rather than extend) the apertures, keeping cue contacts.
    w.add("courier_ion_ceramic","enamel-pearl",join(
          move(scale(ball(1),.051,.045,.112),0,.012,-.018),
          move(box(.050,.012,.075),0,.041,-.021)),parent="reactor_sidearm")
    w.add("courier_ion_coils","ion-teal",repeated(turn(ring(.039,.007),"x",90),
          (1,1,3),(1,1,.025)),(0,0,-.126),parent="reactor_sidearm")
    w.add("porter_disruptor_jacket",leather,join(
          move(scale(ball(1),.054,.058,.100),0,.002,.025),
          move(turn(ring(.050,.009),"x",90),0,0,-.13)),parent="disruptor_prop")
    w.add("porter_disruptor_iris","ion-teal",turn(ring(.037,.006),"x",90),
          (0,0,-.152),parent="disruptor_prop")


def escape_legs(w,root):
    # The escape changes direction at 27 s. Plant the two feet on opposite
    # phases as he backs out of the doorway, runs, then turns for the draw.
    # Indoor pacing is slower than the short dash in the adjoining hallway.
    phase=[(0,0),(24,0),(25.2,12),(26.0,-13),(26.8,12),(27.7,-14),
           (28.6,15),(29.45,-17),(30.25,18),(31.0,-21),(31.55,24),
           (32.0,-24),(32.5,26),(33.0,-27),(33.48,26),(33.97,-25),
           (34.44,24),(34.91,-23),(35.38,22),(35.8,-19),(36.3,15),
           (36.85,-13),(37.4,10),(38.2,-9),(39,7),(40,-7),(41,5),
           (43,0),(46.5,0),(47.4,-12),(48.3,7),(49.55,-4),(50.2,2),(53,0)]
    for side,name in ((-1,"escape_agent_stride"),(1,"escape_agent_right_leg")):
        w.add(name,"slate-overcoat",leg(side),(side*.105,0,0),parent=root,
              spin=points(*[(t,(side*angle,0,side*(2 if angle else 0))) for t,angle in phase]))
        w.add("porter_shoe_"+("left" if side<0 else "right"),"graphite-kid",
              scale(ball(.082),.88,.69,1.71),(side*.01,-.784,-.052),parent=name)
    w.add("escape_agent_balance_arm","slate-overcoat",upper_arm(-1),(-.239,.361,0),parent=root,
          spin=points(*[(t,(.9*angle,0,-7-abs(angle)*.18)) for t,angle in phase]))


def compose(refined=True):
    w = World("Latchkey Protocol",74)
    shell = w.material("ceramic-hull",(.29,.39,.43),roughness=.29,metallic=.7)
    alloy = w.material("rib-alloy",(.58,.37,.17),roughness=.32,metallic=.67)
    ivory = w.material("vented-carbon",(.063,.083,.097),roughness=.40,metallic=.29)
    stars = w.material("orbital-emission",(.30,.49,.68),emission=(.40,.64,.96))
    plaster = w.material("bone-plaster",(.54,.46,.36),roughness=.85)
    floor = w.material("sienna-carpet",(.25,.066,.039),roughness=.96)
    wood = w.material("smoked-walnut",(.19,.087,.043),roughness=.66)
    trim = w.material("aged-bronze",(.68,.37,.12),roughness=.33,metallic=.61)
    fabric = w.material("ivory-linen",(.74,.69,.56),roughness=.96)
    silk = w.material("cyan-velvet",(.018,.25,.26),roughness=.89)
    coat = w.material("teal-suit",(.025,.33,.39),roughness=.57,metallic=.1)
    frost = w.material("jade-trim",(.28,.75,.73),roughness=.40,metallic=.35)
    medic = w.material("slate-overcoat",(.14,.21,.29),roughness=.71)
    guard = w.material("oxblood-jacket",(.35,.092,.071),roughness=.67)
    face = w.material("warm-ochre-skin",(.57,.34,.24),roughness=.79)
    pale = w.material("olive-skin",(.51,.37,.25),roughness=.77)
    walnut = w.material("sepia-skin",(.36,.22,.157),roughness=.81)
    lamp = w.material("lamp-milkglass",(.93,.57,.19),emission=(.98,.64,.22))
    plasma = w.material("ion-teal",(.11,.60,.67),emission=(.34,1.12,1.45))
    paper = w.material("copper-lettering",(.77,.52,.25),emission=(.30,.26,.14))
    w.lamp("warm-room",(-1.1,2.25,-2.7),(1,.77,.58),11,8)
    w.lamp("corridor-blue",(.9,2.34,2.6),(.42,.74,1),13,10)
    w.lamp("orbit-rake",(44,7,6),(.68,.85,1),76,26)
    w.lamp("pulse-reflection",(-.2,1.63,-1.0),(.17,.90,1),21,5)

    # A long tapered ferry, with habitat rim, asymmetrical bridge and twin radiator rails.
    plate = scale(ball(1),3.55,.58,1.13)
    structure = join(plate, move(scale(ball(1),2.5,.42,.80),.71,.32,.16),
                     move(scale(ball(1),1.10,.39,.45),-1.66,.55,0),
                     move(turn(box(.95,.11,.6),"y",-21),1.6,-.21,1.02), softness=.15)
    if refined:
        structure = cut(structure, move(box(1.8,.11,.23),.2,-.28,1.10))
    w.add("mothership_body",shell,structure,(49,3,1.5),spin=points((0,(0,-18,-2)),(9,(0,8,3))))
    w.add("radiator_rails",alloy,shifted([
        (box(2.70,.061,.10),(.12,.025,1.025)), (box(2.70,.061,.10),(.12,.025,-1.025)),
        (box(.35,.19,.54),(2.52,-.16,0)), (repeated(box(.027,.055,.30),(7,1,1),(.60,1,1)),(0,.56,0))
    ]),parent="mothership_body")
    w.add("mothership_windows",stars,shifted([
        (repeated(box(.052,.026,.027),(13,1,1),(.28,1,1)),(-.59,.214,1.012)),
        (repeated(box(.040,.021,.018),(11,1,1),(.30,1,1)),(-.51,.274,-1.011)),
        (turn(cylinder(.19,.10),"z",90),(2.98,-.15,.15)), (turn(cylinder(.19,.10),"z",90),(2.98,-.15,-.15)),
    ]),parent="mothership_body")
    w.add("orbital_parallax",stars,shifted([(ball(r), p) for r,p in (
        (.10,(-6,2,-8)),(.045,(-2,4,-9)),(.08,(.5,-3,-13)),(.075,(3,1,-12)),
        (.11,(6,3,-19)),(.065,(8,-2,-13)),(.06,(-3,1.5,-17)),(.08,(5,6,-15)))]),(49,3,1))

    # Room opens onto the corridor; there is a real doorway hole, hinged separate leaf and hardware.
    w.add("carpet_runner",floor,shifted([(box(3.15,.055,2.66),(0,-.055,-2.61)),
                                        (box(1.43,.055,3.40),(0,-.055,3.39))]))
    room_walls = join(move(box(.12,1.44,2.66),-3.10,1.43,-2.61), move(box(.12,1.44,2.66),3.10,1.43,-2.61),
                      move(box(3.10,1.44,.10),0,1.43,-5.25), move(box(3.10,.09,2.65),0,2.85,-2.60),
                      move(box(1.13,1.39,.11),-1.97,1.40,0),move(box(1.13,1.39,.11),1.97,1.40,0),
                      move(box(.85,.30,.11),0,2.48,0))
    w.add("room_shell",plaster,room_walls)
    w.add("connected_corridor",wood,shifted([
        (box(.10,1.45,3.5),(-1.51,1.42,3.54)), (box(.10,1.45,3.5),(1.51,1.42,3.54)),
        (box(1.51,.09,3.5),(0,2.86,3.54)),(box(1.51,1.45,.12),(0,1.42,7.1)),
    ]))
    w.add("hotel_furniture",wood,shifted([
        (box(.95,.22,1.02),(1.22,.24,-3.29)),(box(1.01,.58,.085),(1.22,.67,-4.36)),
        (box(.26,.29,.32),(2.61,.32,-3.96)),(box(.38,.11,.19),(-2.51,.70,-3.95)),
        (box(.32,.32,.06),(-2.50,1.45,-5.11)),
    ]))
    pillows = [(scale(ball(.27),1.32,.25,.78),(x,.66,-3.93)) for x in (.79,1.65)]
    w.add("bed_linen",fabric,shifted([(box(.91,.10,.96),(1.22,.56,-3.30)),*pillows]))
    w.add("room_textile",silk,shifted([
        (box(.91,.034,.47),(1.22,.68,-2.83)), (box(.043,.59,.80),(-2.98,1.73,-3.30)),
        (box(.028,.26,.23),(-2.43,1.45,-5.02)),
    ]))
    wall_lines = [(box(.026,.028,2.57),(x,.12,-2.57)) for x in (-3,3)]
    corridor_rails = [(box(.020,.028,3.45),(x,y,3.55)) for x in (-1.40,1.40) for y in (.15,1.04)]
    if not refined:
        corridor_rails= corridor_rails[:2]
    w.add("brass_inlays",trim,shifted(wall_lines+corridor_rails+[
        (box(.026,1.05,.030),(-.87,1.07,-.06)), (box(.026,1.05,.030),(.87,1.07,-.06)),
        (box(.90,.023,.030),(0,2.14,-.06)),
    ]))
    w.add("practical_lamp_fixtures",lamp,shifted([
        (cylinder(.17,.093),(2.62,.82,-3.95)), (box(.35,.020,.11),(-1.2,2.72,-2.8)),
        (repeated(box(.21,.026,.12),(1,1,4),(1,1,1.74)),(0,2.75,4.43)),
    ]))
    swing = points((0,(0,0,0)),(21.145,(0,0,0)),(21.33,(0,-108,0)),(21.8,(0,-95,0)),(23,(0,-101,0)))
    door = move(cut(box(.79,1.045,.058), move(box(.57,.79,.030),0,0,-.058)),.79,1.065,0)
    handle=join(box(.020,.13,.024),move(box(.078,.023,.041),-.033,0,-.044))
    w.add("hinged_leaf",wood,join(door,move(handle,1.36,1.03,-.063)),(-.80,0,.020),spin=swing)

    # Properly nested compact rigs. Root pitch gives postural/fall changes without a new skeleton.
    woman = w.add("protagonist_root",coat,body(),(-1.05,.86,-2.48),
        motion=points((0,(-1,-8,-2.4)),(12.70,(-1,-8,-2.4)),(12.92,(-1.05,.86,-2.48)),
                      (18,(-.63,.87,-1.78)),(21.15,(-.40,.88,-.663)),(25,(.44,.86,-1.37)),(30,(.65,.86,-1.77)),
                      (37,(.16,.86,-.67)),(44,(-.34,.86,.50)),(48,(-.41,.86,1.41)),
                      (50,(-.30,.85,2.04)),(51,(-.42,.23,2.56)),(57,(-.42,.23,2.56))),
        spin=points((0,(0,166,0)),(17,(0,68,0)),(22,(-12,164,6)),(27,(0,-79,0)),
                    (34,(0,108,-4)),(45,(0,180,0)),(50,(-8,172,0)),(51,(-74,157,-12))))
    scans=points((0,(0,0,0)),(13.12,(5,2,-3)),(13.7,(-1,-14,2)),(15.7,(1,12,-2)),
                 (17,(0,0,0)),(20.8,(4,-8,0)),(21.3,(0,3,-2)),(25,(-5,11,0)),
                 (27,(0,0,0)),(32,(2,-12,2)),(38,(-1,4,0)),(50,(1,0,0)),(51,(9,-12,7)))
    w.add("protagonist_head",face,head() if refined else scale(ball(.126),.84,1.17,.88),
          (0,.63,-.032),parent=woman,spin=scans if refined else None)
    hair_shape = cut(scale(ball(.133),.95,1,.94),move(box(.13,.089,.12),0,-.030,-.095)) if refined else scale(ball(.133),.87,.76,.87)
    w.add("hair_halo_and_brow",ivory,join(hair_shape,move(box(.094,.015,.033),0,.012,-.090)),
          (0,.048,.018),parent="protagonist_head")
    w.add("left_sleeve_and_hand",coat if refined else frost,upper_arm(-1),(-.215,.356,-.010),parent=woman,
          spin=points((0,(14,0,-8)),(20,(11,0,-21)),(21.2,(37,-11,-34)),(28,(-39,5,-30)),
                      (35,(11,1,-13)),(37,(-9,-2,-10)),(39,(14,0,-11)),
                      (40.2,(-11,2,-13)),(42.4,(12,-1,-10)),(44.2,(-10,1,-9)),
                      (46.1,(9,-1,-13)),(48.2,(-9,0,-8)),(50.2,(16,3,-15)),(51,(5,-4,-27))))
    right = w.add("right_sleeve_and_hand",coat,upper_arm(1),(.214,.355,-.01),parent=woman,
          spin=points((0,(-2,0,10)),(21,(-20,0,28)),(26,(73,0,12)),(29,(82,0,-22)),
                      (36,(61,-11,14)),(45,(16,0,1)),(49,(52,0,16)),(51,(-15,0,17))))
    w.add("protagonist_left_boot",ivory,leg(-1),(-.105,0,0),parent=woman,
          spin=points((0,(0,0,0)),(17,(11,0,0)),(19.2,(-9,0,-3)),(20.55,(7,0,0)),
                      (21.15,(11,0,-1)),(22,(-1,0,0)),(32,(4,0,-1)),(34,(13,0,2)),
                      (36,(-14,0,4)),(37.8,(13,0,-2)),(39.6,(-11,0,2)),(41.4,(13,0,-2)),
                      (43.1,(-15,0,3)),(44.6,(15,0,-4)),(46.1,(-13,0,2)),(47.7,(14,0,-2)),
                      (49.1,(-11,0,1)),(50,(0,0,0))))
    w.add("protagonist_right_boot",ivory,leg(1),(.105,0,0),parent=woman,
          spin=points((0,(0,0,0)),(17,(-7,0,0)),(19.2,(10,0,3)),(20.55,(-7,0,0)),
                      (21.15,(61,4,5)),(22,(-3,0,0)),(32,(-5,0,1)),(34,(-11,0,-2)),
                      (36,(16,0,-2)),(37.8,(-12,0,2)),(39.6,(10,0,-2)),(41.4,(-12,0,2)),
                      (43.1,(14,0,-3)),(44.6,(-13,0,2)),(46.1,(11,0,-2)),(47.7,(-12,0,3)),
                      (49.1,(10,0,-1)),(50,(0,0,0))))
    w.add("reactor_sidearm",trim,join(box(.046,.038,.18),move(box(.034,.064,.048),0,-.047,.053)),
          (.010,-.44,-.10),parent=right)

    escape = w.add("escape_agent",medic,body(1.03),(.98,.88,-2.20),
        motion=points((0,(.98,.88,-2.20)),(22,(.98,.88,-2.20)),(26,(.80,.86,-1.50)),
                      (28,(.40,.84,-1.01)),(31,(.29,.88,-.09)),(33,(.22,.87,1.66)),(36,(.53,.86,3.41)),
                      (43,(.81,.86,4.46)),(48,(.69,.86,4.10)),(53,(.66,.86,3.70))),
        spin=points((0,(0,28,0)),(27,(0,-72,-6)),(32,(-13,169,3)),(37,(-9,183,0)),(46,(0,12,0))))
    w.add("escape_agent_face",pale,head(),(0,.65,-.025),parent=escape)
    if not refined:
        w.add("escape_agent_stride",medic,join(legs(),move(upper_arm(-1),-.23,.37,0)),parent=escape,
              spin=points((0,(0,0,-2)),(28,(6,0,4)),(32,(-16,0,-7)),(36,(14,0,2)),(48,(0,0,0))))
    brace = w.add("escape_agent_drawing_arm",medic,upper_arm(1),(.24,.37,0),parent=escape,
                  spin=points((0,(0,0,12)),(47.25,(-8,0,9)),(48.9,(74,-2,11)),(50.1,(88,0,1)),(53,(76,2,9))))
    w.add("disruptor_prop",shell,join(scale(ball(.14),.30,.42,1.35),move(box(.052,.063,.067),0,-.035,.064),
                                     move(turn(cylinder(.055,.012),"x",90),0,0,-.146)),
          (.005,-.438,-.104),parent=brace)
    other = w.add("hotel_agent",guard,body(.99),(-.96,.87,-.73),
          motion=points((0,(-.96,.87,-.73)),(23,(-.64,.86,-.98)),(27,(-.90,.84,-1.70)),(29.8,(-1.23,.31,-1.28))),
          spin=points((0,(0,-5,0)),(23,(0,37,0)),(28,(9,16,-11)),(29.8,(89,45,-7))))
    w.add("hotel_agent_face",walnut,head(),(0,.64,-.021),parent=other)
    w.add("hotel_agent_boots_and_sleeves",guard,agent_limbs(),parent=other,
          spin=points((0,(1,0,-1)),(26,(4,3,-11)),(30,(14,-2,4))))

    if refined:
        ferry_finish(w)
        suite_finish(w)
        cast_finish(w)
        escape_legs(w,escape)

    lettering=join(stencil("LATCH",.193),move(box(1.48,.013,.018),0,-.42,0),
                   move(box(1.05,.010,.018),0,.36,0))
    w.add("latchkey_lettering",paper,lettering,(-46,2.0,-4.7))

    w.shots = [
        camera("orbital_ferry",0,9,(40,5.3,10),(48.5,3.1,0),eyes=points((0,(40,5.3,10)),(9,(43.6,4.25,7.2))),fov=36),
        camera("quiet_suite",9,17,(-2.15,1.45,-4.03),(-.27,.88,-2.8),eyes=points((9,(-2.15,1.45,-4.03)),(17,(-1.9,1.50,-3.88))),
               targets=points((9,(-.27,.91,-2.8)),(12.6,(-.28,.97,-2.74)),
                              (13.7,(-.58,1.12,-2.57)),(17,(-.50,1.09,-2.16))),fov=57),
        camera("brass_hinge",17,26,(1.55,1.20,-2.05),(-.19,.90,-.31),eyes=points((17,(1.55,1.20,-2.05)),(21.4,(1.44,.98,-1.80)),(26,(1.32,1.34,-2.42))),fov=57),
        camera("agents_and_exit",26,37,(-2.29,1.46,-.76),(.25,1.03,-1.28),
               eyes=points((26,(-2.29,1.46,-.76)),(37,(-1.82,1.44,-1.04))),
               targets=points((26,(.12,1.11,-1.35)),(30,(.28,1.25,-.51)),(37,(.21,1.16,.38))),fov=58),
        camera("frozen_dolly",37,47,(1.04,1.41,-1.94),(-.08,1.01,-.55),
               eyes=points((37,(1.04,1.41,-1.94)),(42,(1.10,1.54,-.98)),(47,(.58,1.30,-.32))),
               targets=points((37,(-.10,1.04,-1.14)),(42,(-.02,1.01,-.45)),(47,(.10,1.14,.18))),fov=53),
        camera("agent_draws",47,59,(-.98,1.29,1.01),(.36,1.11,3.82),
               eyes=points((47,(-.98,1.29,1.01)),(59,(-.76,1.33,2.02))),
               targets=points((47,(.35,1.07,3.54)),(56,(.44,1.18,3.78)),(59,(-.23,1.06,2.36))),fov=49),
        camera("fall_and_exit",59,66,(1.18,1.05,3.55),(-.32,.59,2.42),
               eyes=points((59,(1.18,1.05,3.55)),(66,(.63,.77,2.91))),fov=56),
        camera("latchkey_end",66,74,(-46,2,-.58),(-46,2,-4.70),
               eyes=points((66,(-46,2,-.58)),(74,(-46,2,-1.33))),fov=46),
    ]
    # Receiver and muzzle are evaluated in the exact articulated scene before
    # generating the in-world effect tracks; action and presentation clocks
    # are bound independently by the film compiler.
    from nw13_scene import compile_scene
    scene=compile_scene(w.documents()[1])
    hidden=(12,-12,30)
    arc_source=at(scene,"reactor_sidearm",27.05,(0,0,-.18))
    disrupted_by=at(scene,"disruptor_prop",49.90,(0,0,-.158))
    arc_hit=surface_contact(w,scene,"hotel_agent",27.18,arc_source)
    disruptor_hit=surface_contact(w,scene,"protagonist_root",50.09,disrupted_by)
    w.anchors.update(arc=arc_hit, disruptor=disruptor_hit)
    add_beams(w,"corridor_energy_ray",plasma,hidden,[
        (27.05,27.18,arc_source,arc_hit),(49.90,50.09,disrupted_by,disruptor_hit)],half=.56,radius=.027)
    w.add("ion_assembly",plasma,turn(ring(.43,.028),"x",72),hidden,
          motion=[(0,hidden,"step"),(12.75,(-1.05,1.11,-2.48),"step"),(13.35,hidden,"step"),
                  (27.18,arc_hit,"step"),(27.38,hidden,"step"),
                  (50.09,disruptor_hit,"step"),(50.39,hidden,"step")],
          scale_keys=points((0,(1,1,1)),(12.70,(.77,.52,.77)),(13.28,(1.6,2,1.6)),
                            (27.17,(.24,.35,.19)),(27.37,(.95,.75,.82)),
                            (50.08,(.29,.48,.29)),(50.39,(1.13,1.32,.98))))
    flash=next(light for light in w.lights if light["id"]=="pulse-reflection")
    flash["position"]=[round(c+.09*(a-c),6) for a,c in zip(arc_source,arc_hit,strict=True)]
    actions = [
        ("teleport-rise",12.75,1.37,60,"transit-swell",.85),
        ("teleport-lock",13.06,.72,76,"title-chime",.72),
        ("heel-contact",20.77,.34,40,"boot-sole",.79),
        ("door-kick",21.15,.79,30,"breach-shell",.93),
        ("door-stop",21.8,.41,42,"boot-sole",.78),
        ("arc-onset",27.05,.48,79,"arc-sidearm",.93),
        ("arc-contact",27.18,.38,46,"boot-sole",.70),
        ("red-agent-fall",29.8,.68,40,"fall-contact",.83),
        ("escape-first-step",31.0,.36,40,"boot-sole",.71),
        ("escape-second-step",33.0,.34,39,"boot-sole",.67),
        ("hall-step",35.8,.39,45,"boot-sole",.74),
        ("freeze-texture",39,4.2,53,"temporal-wash",.76),
        ("draw-latch",47.35,.34,48,"boot-sole",.66),
        ("disruptor",49.9,.70,48,"disruptor-body",.97),
        ("disruptor-halo",50.09,.99,68,"arc-sidearm",.54),
        ("floor-contact",51,.78,34,"fall-contact",.85),
        ("ending-chime",66,2.8,74,"title-chime",.87),
    ]
    bound = {id:id for id,*_ in actions if id not in {"freeze-texture","ending-chime"}}
    w.cues = [{"id":id,"tick":tick(t),"kind":"action","policy":"one-shot"} for id,t,*_ in actions if id in bound]
    return w, actions, bound
