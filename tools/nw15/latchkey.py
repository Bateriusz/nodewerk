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
    w.add("protagonist_head",face,head() if refined else scale(ball(.126),.84,1.17,.88),(0,.63,-.032),parent=woman)
    hair_shape = cut(scale(ball(.133),.95,1,.94),move(box(.13,.089,.12),0,-.030,-.095)) if refined else scale(ball(.133),.87,.76,.87)
    w.add("hair_halo_and_brow",ivory,join(hair_shape,move(box(.094,.015,.033),0,.012,-.090)),
          (0,.678,-.014),parent=woman)
    w.add("left_sleeve_and_hand",frost,upper_arm(-1),(-.215,.356,-.010),parent=woman,
          spin=points((0,(14,0,-8)),(20,(11,0,-21)),(21.2,(37,-11,-34)),(28,(-39,5,-30)),(39,(14,0,-11))))
    right = w.add("right_sleeve_and_hand",coat,upper_arm(1),(.214,.355,-.01),parent=woman,
          spin=points((0,(-2,0,10)),(21,(-20,0,28)),(26,(73,0,12)),(29,(82,0,-22)),
                      (36,(61,-11,14)),(45,(16,0,1)),(49,(52,0,16)),(51,(-15,0,17))))
    w.add("protagonist_left_boot",ivory,leg(-1),(-.105,0,0),parent=woman,
          spin=points((0,(0,0,0)),(17,(11,0,0)),(19.2,(-9,0,-3)),(20.55,(7,0,0)),
                      (21.15,(11,0,-1)),(22,(-1,0,0)),(36,(-14,0,4)),(46,(12,0,-5)),(50,(0,0,0))))
    w.add("protagonist_right_boot",ivory,leg(1),(.105,0,0),parent=woman,
          spin=points((0,(0,0,0)),(17,(-7,0,0)),(19.2,(10,0,3)),(20.55,(-7,0,0)),
                      (21.15,(61,4,5)),(22,(-3,0,0)),(36,(16,0,-2)),(46,(-12,0,3)),(50,(0,0,0))))
    w.add("reactor_sidearm",trim,join(box(.046,.038,.18),move(box(.034,.064,.048),0,-.047,.053)),
          (.010,-.44,-.10),parent=right)

    escape = w.add("escape_agent",medic,body(1.03),(.98,.88,-2.20),
        motion=points((0,(.98,.88,-2.20)),(22,(.98,.88,-2.20)),(26,(.80,.86,-1.50)),
                      (28,(.40,.84,-1.01)),(31,(.29,.88,-.09)),(33,(.22,.87,1.66)),(36,(.53,.86,3.41)),
                      (43,(.81,.86,4.46)),(48,(.69,.86,4.10)),(53,(.66,.86,3.70))),
        spin=points((0,(0,28,0)),(27,(0,-72,-6)),(32,(-13,169,3)),(37,(-9,183,0)),(46,(0,12,0))))
    w.add("escape_agent_face",pale,head(),(0,.65,-.025),parent=escape)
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

    lettering=join(stencil("LATCH",.193),move(box(1.48,.013,.018),0,-.42,0),
                   move(box(1.05,.010,.018),0,.36,0))
    w.add("latchkey_lettering",paper,lettering,(-46,2.0,-4.7))

    w.shots = [
        camera("orbital_ferry",0,9,(40,5.3,10),(48.5,3.1,0),eyes=points((0,(40,5.3,10)),(9,(43.6,4.25,7.2))),fov=45),
        camera("quiet_suite",9,17,(-2.15,1.45,-4.03),(-.27,.88,-2.8),eyes=points((9,(-2.15,1.45,-4.03)),(17,(-1.9,1.50,-3.88))),fov=61),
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
