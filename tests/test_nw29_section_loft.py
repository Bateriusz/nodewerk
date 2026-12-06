"""Portable section topology, field/broad-phase bounds and linked Studio controls."""
import json
import math
from pathlib import Path
import random
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import geometry_dag
import nw03_compiler as compiler
import nw08_editor
import nw13_film as film
import nw13_geometry as geom
import section_loft as loft
import section_loft_proof as proof

ROWS=[[-.8,-.25,0,.4,.32],[-.35,-.18,.025,.62,.48],[.1,.02,.08,.72,.56],[.54,.12,.02,.50,.40],[.82,.16,-.05,.26,.23]]

def recipe(rows=ROWS):
    return dict(id='solid',operator=loft.OP,version='1.0.0',children=[],
                parameters={'sections':json.dumps(rows,separators=(',',':'))})
def surface(p,y,a):
    x,z,rx,rz=p.at(y)
    return x+rx*math.cos(a),y,z+rz*math.sin(a)
def norm(a):
    d=math.hypot(*a);return tuple(x/d for x in a)
def distance(a,b):
    return math.dist(a,b)
def field_normal(f,xyz,h=1e-5):
    return norm([f([x+(h if i==j else 0) for i,x in enumerate(xyz)])-
                 f([x-(h if i==j else 0) for i,x in enumerate(xyz)]) for j in range(3)])
def test_resolved_closed_sections_caps_and_periodic_derivative():
    n=recipe();p=geom.loft_profile(n['parameters']);f=p.field
    xs=[p.knots[0],-.61,-.3,.04,.22,.71,p.knots[-1]]
    for y in xs:
        for i in range(48):
            pt=surface(p,y,i*math.tau/48)
            assert abs(f(pt))<1e-7
            assert geom.bounds_node(n).contains(pt)
    for y,d in [(p.knots[0],-1),(p.knots[-1],1)]:
        cx,cz,_,_=p.at(y)
        assert f([cx,y+d*.01,cz])==pytest.approx(.01)
        assert f([cx,y-d*.01,cz])<0
        assert field_normal(f,[cx,y,cz])==pytest.approx([0,d,0])
    for y in p.knots[1:-1]:
        a=field_normal(f,surface(p,y-1e-4,1.1))
        b=field_normal(f,surface(p,y+1e-4,1.1))
        assert distance(a,b)<.006
    a,b=[field_normal(f,surface(p,.02,t)) for t in (1e-5,math.tau-1e-5)]
    assert distance(a,b)<.0001

@pytest.mark.parametrize('bad',[[],[[0,0,0,1,1]],[[0,0,0,0,1],[1,0,0,1,1]],[[0,0,0,1,1],[0,0,0,2,2]],
    [[0,0,0,1,1],[1,0,0,True,1]],[[0,0,0,1,1],[1e-50,0,0,1,1]],[[0,0,0,1,1],[1,1e6,0,1e-6,1]],
    [[0,0,0,1,1],[1,0,0,1]],[[0,0,0,1,1],[1,0,0,float('nan'),1]]],
    ids=['empty','one','pinch','repeat-y','boolean','collapsed-y','unresolvable-radius','layout','nan'])
def test_invalid_or_unrepresentable_station_fails_closed(bad):
    with pytest.raises(geom.GeometryError):
        geom.prepare(dict(format=geom.FORMAT,schema_version=1,root=recipe(bad)))

def test_broad_phase_encloses_random_positive_sublevels_and_actual_gradient():
    n=recipe();p=geom.loft_profile(n['parameters']);gen=random.Random(243)
    domain=geom.bounds_node(n)
    for _ in range(800):
        a=[gen.uniform(-3,3) for _ in range(3)]
        b=[v+gen.uniform(-.07,.07) for v in a]
        fa,fb=geom.evaluate_node(n,a),geom.evaluate_node(n,b)
        assert abs(fa-fb)<=p.lip*distance(a,b)+1e-12
        if fa>0:
            assert geom.bounds_node(n,fa+1e-7).contains(a)
    for t in [0,.001,p.rmin*.96,p.rmin,p.rmin*2]:
        assert geom.bounds_node(n,t).contains(domain.minimum)
        assert geom.bounds_node(n,t).contains(domain.maximum)
    # A legitimate eccentric profile and finite steep interval are allowed.
    unusual=geom.loft_profile(recipe([[-.001,0,0,.1,.11],[.003,.9,-.6,.02,.45]])['parameters'])
    assert unusual.lip>100
    with pytest.raises(geom.GeometryError): geom.loft_profile({"sections":loft.DEFAULT,"extra":2})

def test_stock_march_hits_side_and_caps_instead_of_skipping_taper():
    n=recipe();p=geom.prepare(dict(format=geom.FORMAT,schema_version=1,root=n))
    profile=geom.loft_profile(n['parameters'])
    for y in (-.6,.06,.33,.7):
        x,z,rx,rz=profile.at(y)
        for start,d,expected in [((x+3,y,z),(-1,0,0),3-rx),((x,y,z-3),(0,0,1),3-rz)]:
            hit=geom.ray_march(p,start,d,max_steps=512,epsilon=1e-6)
            assert hit.distance==pytest.approx(expected,abs=1e-5) and not hit.exhausted
    cx,cz,_,_=profile.at(profile.knots[-1])
    assert geom.ray_march(p,(cx,3,cz),(0,-1,0)).distance==pytest.approx(3-profile.knots[-1],abs=.0002)

def test_work_memory_control_and_opt_in_hlsl():
    n=recipe();p=loft.profile(n['parameters'])
    assert geom.prepare({'schema_version':1,'root':n}).stats['evaluation_steps']==p.work
    with pytest.raises(geom.GeometryError,match='max_evaluation_steps'):
        geometry_dag.prepare(n,[n],{'max_evaluation_steps':p.work-1})
    linear=recipe([[j,0,0,1,1] for j in range(482)])
    p2=loft.profile(linear['parameters'])
    assert p2.work<=p.work+8 and p2.memory>p.memory*100
    assert 'saturate' in film._sdf(n,{},production=True)
    assert 'saturate' not in film._sdf(dict(operator='nw.geom.sphere',parameters={'radius':1},children=[]),{})
    with pytest.raises(geom.GeometryError):geometry_dag.prepare(linear,[linear],{'max_memory_bytes':2048})

def test_direct_graph_editor_and_two_clock_windows(tmp_path):
    import nw20_composition
    graph=proof.stage(tmp_path/'control');child=graph.parent/proof.CONTROL.name
    film0=nw20_composition.read(compiler.load_graph(graph))
    assert len(film0.clips)==2 and len(film0.score)>0
    edit=nw08_editor.GraphEditorSession.open(child);old=edit.semantic_digest
    r=json.loads(edit.node('vessel_sections').params['sections'][0]);r[1][1]=.215
    result=edit.set_parameter('vessel_sections','sections',[json.dumps(r,separators=(',',':'))])
    assert result.valid and old!=result.semantic_digest
    edit.save(child);assert nw08_editor.GraphEditorSession.open(child).semantic_digest==result.semantic_digest

def test_planner_runs_the_windows_control_only_when_affected_or_comprehensive():
    sys.path.insert(0,str(ROOT/'tools/ci'));import product_plan as pp
    def plan(paths):return pp.make('pull_request',paths,'a'*40,'b'*40,'c'*40)
    for path in ('tools/section_loft.py','fixtures/section_loft/vessel.nwgraph','tools/section_loft_proof.py','tools/nw13_film.py'):
        p=plan([path]);assert p['section_loft_proof'] and p['jobs'][pp.WHOLE_FILM_JOB]
    assert not plan([pp.WHOLE_FILM_GRAPH])['section_loft_proof']
