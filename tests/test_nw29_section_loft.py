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
        p=plan([path]);assert p['section_loft_contract'] and not p['section_loft_proof'] and p['jobs'][pp.WHOLE_FILM_JOB]
        legacy=pp.make('pull_request',[path],'a'*40,'b'*40,'c'*40,legacy_demo=True)
        assert legacy['section_loft_proof'] and 'section_loft_contract' not in legacy
    assert plan([pp.WHOLE_FILM_GRAPH])['section_loft_contract']
    assert not plan(['docs/section-loft.md'])['section_loft_contract']

def test_skinny_station_stock_film_cpu_hits_and_misses_at_unmodified_epsilon():
    rows=[[-.82,0,0,.0004,.3],[-.3,0,0,.0004,.3],[.2,0,0,.7,.3],[.8,0,0,.7,.3]]
    doc=compiler.load_graph(proof.CONTROL);root,=compiler._reachable_shader_roots(doc)
    doc.nodes['vessel_sections'].params['sections']=[json.dumps(rows)]
    oracle=film.FrameOracle(doc,root)
    assert oracle.renderer.epsilon==.0008
    hit=oracle.renderer.trace((2,-.5,0),(-1,0,0))
    assert hit and abs(hit.position[0]-.0004)<=.0008
    assert oracle.renderer.trace((.3,-.5,2),(0,0,-1)) is None
    assert 'nwSectionEllipseDistance' in film._sdf(recipe(rows),{},production=True)


def test_offset_centers_preserve_shared_tangent_and_representable_common_normals():
    rows=[[0,32768,0,.4,.32],[.002,32768.00390625,0,.4,.32],[1.002,32769.95703125,0,.4,.32]]
    p=loft.parse(json.dumps(rows));y=p.knots[1]
    near=[field_normal(p.field,surface(p,y+t,0),1e-8) for t in (-1e-7,1e-7)]
    assert math.degrees(math.acos(min(1.,sum(x*y for x,y in zip(*near)))))<.1
    assert p.segments[0][3]==p.segments[1][2]
    import struct
    val=131072.;eps=.0008
    q=loft.parse(json.dumps([[val,val,val,.375,.5],[val+1,val,val,.375,.5]]))
    pos=(val,val+.5,val+.5);nn=[]
    for axis in range(3):
        hi=list(pos);lo=list(pos);u=struct.unpack('<I',struct.pack('<f',pos[axis]))[0]
        assert loft.f32(pos[axis]-2*eps)==loft.f32(pos[axis]+2*eps)==pos[axis]
        hi[axis]=struct.unpack('<f',struct.pack('<I',u+1))[0]
        lo[axis]=struct.unpack('<f',struct.pack('<I',u-1))[0]
        h=max(hi[axis]-pos[axis],pos[axis]-lo[axis]);hi[axis]=loft.f32(pos[axis]+h);lo[axis]=loft.f32(pos[axis]-h)
        nn.append((q.field(hi)-q.field(lo))/(hi[axis]-lo[axis]))
    assert norm(nn)==pytest.approx((0,0,1))
    # Clipped/elliptical distance, through the real compiler, emits a valid width.
    child=compiler.load_graph(proof.CONTROL)
    child.nodes['vessel_sections'].params['sections']=[json.dumps([[0,val,val,.375,.5],[1,val,val,.375,.5]])]
    node,=compiler._reachable_shader_roots(child)
    scene=json.loads(node.params['scene'][0]);scene['objects'][0]['transform']={'position':[-val,0,-val]}
    node.params['scene']=[json.dumps(scene)]
    generated,issues=compiler.lower_to_fused_hlsl(child)
    assert not issues and 'hi[axis]-lo[axis]' in generated[0].hlsl


def test_studio_rejects_bad_sections_without_replacing_last_valid_saved_doc(tmp_path):
    base=proof.stage(tmp_path/'graph');fn=base.parent/proof.CONTROL.name
    editor=nw08_editor.GraphEditorSession.open(fn);prior=fn.read_bytes();digest=editor.semantic_digest
    valid=editor.node('vessel_sections').params['sections'][0]
    for args in ([valid,'junk'],['not JSON'],['[[0,0,0,1,1],[1,0,0,0,1]]']):
        result=editor.set_parameter('vessel_sections','sections',args)
        assert not result.valid and editor.semantic_digest==digest and fn.read_bytes()==prior
        assert nw08_editor.GraphEditorSession.open(fn).semantic_digest==digest
        direct=compiler.load_graph(fn);n,=compiler._reachable_shader_roots(direct)
        direct.nodes['vessel_sections'].params['sections']=args
        with pytest.raises((ValueError,geom.GeometryError)):film.graph_geometry(direct,n)


def test_selected_delivery_and_missing_receipts_are_mandatory(monkeypatch,tmp_path):
    import section_loft_delivery as d
    import payload
    from test_ci_product_plan import states
    pp=d.product_plan
    for changes in (pp.WHOLE_FILM_GRAPH,'tools/nw03_compiler.py','tools/nw05_optimizer.py','src/graph/nw_graph.cpp','tools/nw08_editor.py',
                    'shaders/nw13/film.hlsl','tools/film_resources.py','tools/film_pe.py','fixtures/whole_film/sopho-b-control-00.json'):
        current=pp.make('pull_request',[changes],'a'*40,'b'*40,'c'*40)
        assert current['section_loft_contract'] and not current['section_loft_proof']
        pp.verdict(current,states(current))
        for key in ('bounded_loft','bounded_loft_id'):
            incomplete=states(current);incomplete[pp.WHOLE_FILM_JOB]['outputs'].pop(key)
            with pytest.raises(ValueError,match='bounded_loft payload'):pp.verdict(current,incomplete)
        plan=pp.make('pull_request',[changes],'a'*40,'b'*40,'c'*40,legacy_demo=True)
        assert plan['section_loft_proof'] and plan['jobs'][pp.WHOLE_FILM_JOB]
        ok=states(plan);pp.verdict(plan,ok)
        for key in ('loft','loft_id'):
            incomplete=states(plan);incomplete[pp.WHOLE_FILM_JOB]['outputs'].pop(key)
            with pytest.raises(ValueError,match='loft payload'):pp.verdict(plan,incomplete)
    import zlib
    for data in (b'bad',zlib.compress(b'short'),zlib.compress(b'x')+b'trailing'):
        with pytest.raises((ValueError,zlib.error)):d.exact_frame(data)
    monkeypatch.setenv('GITHUB_RUN_ID','42');monkeypatch.setenv('GITHUB_RUN_ATTEMPT','1')
    (tmp_path/'section-loft.exe').write_bytes(b'test coverage only')
    item=payload.bind(tmp_path,plan,pp.SECTION_LOFT_ROLE)
    assert item['run']=='42' and item['attempt']=='1' and item['configuration']==pp.SECTION_LOFT_ROLE
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT','2')
    assert item!=payload.bind(tmp_path,plan,pp.SECTION_LOFT_ROLE)


def test_returned_edge_pixels_bind_to_actual_cameras_and_do_not_accept_blank_witness(tmp_path):
    import section_loft_delivery as d
    for case,ticks in d.EDGE_TICKS.items():
        parent=proof.stage(tmp_path/case);child=parent.parent/proof.CONTROL.name
        d.edge_source(child,case);ref=d.oracle(child)
        for tick in ticks:
            values=[ref.render_crop(tick,(x,y,x+1,y+1)) for x,y in d.EDGE_PIXELS]
            d.check_edge(values,ref,case,tick)
            broken=[list(r) for r in values];broken[0][0]+=.1
            with pytest.raises(ValueError,match='Common edge mismatch'):d.check_edge(broken,ref,case,tick)
    with pytest.raises(ValueError,match='missing edge'):d.verify_edges(tmp_path,{})

def test_extreme_metric_derivative_rejects_cleanly_before_float32_conversion():
    with pytest.raises(ValueError,match='slopes exceed'):
        loft.parse(json.dumps([[0,0,0,1,1],[1e-37,1e5,0,1,1],[2e-37,2e5,0,1,1]]))

def test_thin_large_origin_rebases_before_bounds_ray_and_cs_final_lowering(tmp_path):
    import section_loft_delivery as d
    parent=proof.stage(tmp_path/'control');child=parent.parent/proof.CONTROL.name
    d.edge_source(child,'thin-offset');doc=compiler.load_graph(child);root,=compiler._reachable_shader_roots(doc)
    raw=child.read_bytes();ref=film.FrameOracle(doc,root)
    assert '131072' in raw.decode() and abs(ref.renderer.field_domains['vessel_sections'].maximum[0])<.014
    a=ref.renderer.trace((2,.5,0),(-1,0,0));assert a and a.position[0]==pytest.approx(.01,abs=.0008)
    assert a.normal==pytest.approx((1,0,0))
    assert ref.renderer.trace((.03,.5,2),(0,0,-1)) is None
    shaders,issues=compiler.lower_to_fused_hlsl(doc,portable_scene=True)
    assert not issues and '131072.0' not in shaders[0].hlsl and child.read_bytes()==raw
    # Both original direct cameras and the independently source-derived edge points are tested.
    for tick in d.EDGE_TICKS['thin-offset']:
        pixels=[ref.render_crop(tick,(x,y,x+1,y+1)) for x,y in d.EDGE_PIXELS]
        d.check_edge(pixels,ref,'thin-offset',tick)


def test_long_slope_fails_at_shared_studio_and_compiler_boundary(tmp_path):
    import section_loft_delivery as d
    parent,report=d.rejected_source(tmp_path);assert report['diagnostic']=='invalid_geometry_precision'
    src=proof.stage(tmp_path/'editor').parent/proof.CONTROL.name
    edit=nw08_editor.GraphEditorSession.open(src);old=src.read_bytes()
    result=edit.set_parameter('vessel_sections','sections',['[[-65536,-65536,0,.015625,.015625],[65536,65536,0,.015625,.015625]]'.replace(',.',',0.')])
    assert not result.valid and src.read_bytes()==old and any(e['code']=='invalid_geometry_precision' for e in result.diagnostics)
    assert 'section precision exceeds' in str(result.diagnostics)
    with pytest.raises(compiler.CompilerError) as err:
        compiler.load_graph(parent.parent/proof.CONTROL.name)
    assert any(e['code']=='invalid_geometry_precision' and 'section precision exceeds' in e['message']
               for e in err.value.diagnostics)


def test_staging_excludes_actual_compiler_auxiliary_trees(tmp_path):
    import os,shutil
    import section_loft_delivery as d
    dxc=shutil.which('dxc') or os.environ.get('NW_DEV_DXC')
    opts=[]
    if not dxc:
        # Exercise the actual CLI and its side files even on portable workers.
        # Windows delivery separately requires the pinned compiler and D3D readback.
        import nw08_test_toolchain
        dxc=nw08_test_toolchain.create_toolchain(tmp_path/'toolchain')['dxc'];opts=['--allow-test-payloads']
    src=proof.stage(tmp_path/'source')
    if opts:src=src.parent/proof.CONTROL.name  # fixture-only compiler never masquerades as a release-film tool
    out=tmp_path/'delivery';out.mkdir();scratch=tmp_path/'build';scratch.mkdir()
    target=out/'edge-taper.nwp';d.export_private(src,target,scratch,dxc,scratch/'cache',options=opts,development=True)
    assert {q.name for q in out.iterdir()}=={'edge-taper.nwp'}
    assert (scratch/'edge-taper.export').is_dir() and list((scratch/'edge-taper.export').rglob('*'))
    assert target.read_bytes()==(scratch/target.name).read_bytes()
    with pytest.raises(ValueError,match='unsafe proof staging'):d.export_private(src,target,scratch,dxc,scratch/'cache')

def test_recentered_track_is_identical_in_reference_and_preserves_editable_values():
    import copy
    v=131072;rows=[[v,v,v,.01,.5],[v+1,v,v,.01,.5]]
    solid=recipe(rows); keys=[{'tick':0,'value':[-v]*3},{'tick':2400,'value':[-v+1,-v,-v]}]
    original=copy.deepcopy(keys)
    scene={'objects':[{'id':'body','geometry':'solid','transform':{'position':[-v]*3},
                       'tracks':[{'channel':'transform.position','keys':copy.deepcopy(keys)}]}]}
    loft.prepare_scene({'solid':solid},scene,.0008)
    body=scene['objects'][0];p=loft.profile(solid['parameters'])
    assert keys==original and body['transform']['position']==[0,.5,0]
    assert [row['value'] for row in body['tracks'][0]['keys']]==[[0,.5,0],[1,.5,0]]
    assert p.knots==(-.5,.5) and p.field((.01,0,0))==pytest.approx(0,abs=1e-8)


def test_precision_loss_inside_composed_transform_is_not_silently_admitted():
    solid=recipe([[0,0,0,.01,.5],[1,0,0,.01,.5]])
    node={'id':'offset','operator':'nw.geom.translate','version':'1.0.0',
          'children':[solid],'parameters':{'offset':[131072,0,0]}}
    scene={'objects':[{'id':'body','geometry':'offset','transform':{'position':[-131072,0,0]}}]}
    with pytest.raises(ValueError,match='section precision exceeds'):
        loft.prepare_scene({'solid':solid,'offset':node},scene,.0008)
    scene['objects'][0]['transform']['position']=[0,0,0]
    with pytest.raises(ValueError,match='evaluated geometry space'):
        loft.prepare_scene({'solid':solid,'offset':node},scene,.0008)
    scene['objects'][0].update(geometry='solid',parent='fixture')
    scene['objects'].append({'id':'fixture','transform':{'position':[131072,0,0]}})
    with pytest.raises(ValueError,match='transform hierarchy'):
        loft.prepare_scene({'solid':solid},scene,.0008)


def test_transformed_ray_precision_includes_actual_scale_and_parent_track(tmp_path):
    import copy
    import section_loft_delivery as d
    parent,report=d.rejected_source(tmp_path,d.TRANSFORM_SCALE)
    assert report['diagnostic']=='invalid_geometry_precision'
    child=parent.parent/proof.CONTROL.name
    with pytest.raises(compiler.CompilerError) as err: compiler.load_graph(child)
    assert 'transformed ray interval' in str(err.value.diagnostics)
    src=proof.stage(tmp_path/'positive').parent/proof.CONTROL.name
    edit=nw08_editor.GraphEditorSession.open(src);old=src.read_bytes()
    node,=compiler._reachable_shader_roots(compiler.load_graph(src))
    draw=json.loads(node.params['scene'][0]);head=draw['objects'][0]
    # The same contour, under a representable minification, remains editable
    # and goes through the real production admission / ray.
    assert edit.set_parameter('vessel_sections','sections',['[[0,0,0,0.01,0.5],[1,0,0,0.01,0.5]]']).valid
    head.setdefault('transform',{})['scale']=[.5,1,1]
    assert edit.set_parameter(node.node_id,'scene',[json.dumps(draw)]).valid
    edit.save(src);saved=src.read_bytes();assert saved!=old
    doc=compiler.load_graph(src);n,=compiler._reachable_shader_roots(doc)
    hit=film.FrameOracle(doc,n).renderer.trace((2,.5,0),(-1,0,0))
    assert hit and abs(hit.position[0]-.005)<=.0008 and hit.normal==pytest.approx((1,0,0))
    dcopy=copy.deepcopy(draw);o=dcopy['objects'][0]
    par=copy.deepcopy(o);par['id']='parent_frame';par['transform']={'scale':[1,1,1]};o['parent']='parent_frame'
    q=2**-16;par['tracks']=[dict(channel='transform.scale', value_type='vec3', keys=[
        dict(tick=0,value=[1,1,1],interpolation='step'),dict(tick=2400,value=[q,1,1],interpolation='linear'),
        dict(tick=4800,value=[1,1,1],interpolation='smoothstep')])]
    dcopy['objects'].append(par)
    r=edit.set_parameter(node.node_id,'scene',[json.dumps(dcopy)])
    assert not r.valid and any(e['code']=='invalid_geometry_precision' for e in r.diagnostics)
    edit.save(src)  # invalid atomic parameter edit was not installed
    assert src.read_bytes()==saved


def test_metric_step_resolves_near_contact_at_the_selected_ray_range():
    import copy
    # The same steep local lean, epsilon, coordinates and station precision;
    # only reachable absolute ray-t changes. eps/L must advance in binary32.
    r=recipe([[0,0,0,.1,.1],[.002,.08,0,.1,.1]])
    sc={'objects':[{'id':'body','geometry':'solid'}]}
    loft.prepare_scene({'solid':copy.deepcopy(r)},copy.deepcopy(sc),.0008,15)
    with pytest.raises(ValueError,match='transformed ray interval'):
        loft.prepare_scene({'solid':copy.deepcopy(r)},copy.deepcopy(sc),.0008,150)


def test_live_composition_roundoff_is_bounded_by_geometry_not_parent_count(tmp_path):
    import section_loft_delivery as d
    parent,report=d.rejected_source(tmp_path,d.COMPOSED_CHAIN)
    child=parent.parent/'vessel.nwgraph'
    _,old_errors=compiler.parse_graph_text(child.read_text())
    assert report['diagnostic']=='invalid_geometry_precision' and any('composed inverse' in e['message'] for e in old_errors)
    # Reproduce the evaluator's authored translation and the wrong rounded
    # GPU chain at tick 0. A nominally tiny per-term error can move the ray
    # outside the exact ellipse (> the original epsilon) after cancellation.
    acc=4.
    for _ in range(256):acc=loft.f32(acc+loft.f32(1e-7))
    assert loft.f32(acc-4)==0 and 256e-7-1.3e-5>1e-5
    # Same 258 objects, same live curves and same world trajectory. Move the
    # equal and opposite root/leaf shifts to zero to eliminate cancellation.
    doc,_=compiler.parse_graph_text(child.read_text());n=doc.nodes['film']
    scene=json.loads(n.params['scene'][0]);scene['objects'][0]['transform']['position']=[0,0,0]
    scene['objects'][1]['transform']['position']=[0,0,0]
    n.params['scene']=[json.dumps(scene,separators=(',',':'),sort_keys=True)]
    obj=child.read_text().splitlines();i=next(i for i,v in enumerate(obj) if v.startswith('  param scene '))
    obj[i]='  param scene '+json.dumps(n.params['scene'][0]);child.write_text('\n'.join(obj)+'\n')
    c=compiler.load_graph(child);node,=compiler._reachable_shader_roots(c)
    oracle=film.FrameOracle(c,node);rgba,depth,_=oracle.sample(0,(959,539,960,540))
    assert .145<depth[0]<.15 and rgba[1]>.09
    import nw20_composition
    assert len(nw20_composition.read(compiler.load_graph(parent)).clips)==2
    # The original remote +/-4 endpoints are also safe when *truly* static:
    # stock production contract folds the affine chain in compiler precision.
    scene['objects'][0]['transform']['position']=[-4,0,0]
    scene['objects'][1]['transform']['position']=[4,0,0]
    for carrier in scene['objects'][2:]:
        carrier['transform']={'position':carrier.pop('tracks')[0]['keys'][0]['value']}
    obj[i]='  param scene '+json.dumps(json.dumps(scene,separators=(',',':'),sort_keys=True));child.write_text('\n'.join(obj)+'\n')
    c=compiler.load_graph(child);node,=compiler._reachable_shader_roots(c)
    rgba,depth,_=film.FrameOracle(c,node).sample(0,(959,539,960,540))
    assert .145<depth[0]<.15 and rgba[1]>.09


def test_mixed_affine_error_bound_includes_nonfused_binary32_dots():
    import nw13_scene as sc
    from nw13_render import invert_matrix
    rng=random.Random(38403)
    def mul32(a,b):
        def dot(row,col):
            value=0.
            for x,y in zip(row,col):value=loft.f32(value+loft.f32(x*y))
            return value
        return [[dot(row,col) for col in zip(*b)] for row in a]
    for _ in range(32):
        factors=[];src={}
        for i in range(5):
            pos=tuple(rng.uniform(-2,2) for _ in range(3));rot=tuple(rng.choice((0.,rng.uniform(-65,75))) for _ in range(3))
            scale=tuple(rng.choice((1.,rng.uniform(.55,1.8))) for _ in range(3));key=str(i)
            src[key]={'id':key,'parent':str(i-1) if i else None,'transform':{'position':pos,'rotation':rot,'scale':scale}}
            m=invert_matrix(sc.transform_matrix(pos,rot,scale));factors.append([[loft.f32(x) for x in row] for row in m])
        a=b=factors[-1]
        for x in reversed(factors[:-1]):a=loft._mat(a,x);b=mul32(b,x)
        world=sc.transform_point(invert_matrix(a),(.3,-.4,.15))
        diff=math.dist(sc.transform_point(a,world),sc.transform_point(b,world))
        assert diff<=loft._component_error(src['4'],src,{},1.,1.,False)


def test_live_constant_phase_matches_equivalent_foreground_and_native_scene_inputs(tmp_path):
    import film_scene_table as table
    import section_loft_delivery as d
    parent=proof.stage(tmp_path/'live');child=parent.parent/proof.CONTROL.name
    d.edge_source(child,'live-phase');old=child.read_bytes()
    result=[]
    for number in (17881,241):
        doc=compiler.load_graph(child);node,=compiler._reachable_shader_roots(doc)
        authored=json.loads(node.params['scene'][0]);authored['objects'][0]['transform']['rotation'][2]=number
        node.params['scene']=[json.dumps(authored,separators=(',',':'),sort_keys=True)]
        data,_,_=film.admit_film(doc,node,portable_scene=True);_,_,_,scene,_,_=data
        obj=scene.objects['vessel'];assert obj.rotation[2]==241 and 'transform.position' in obj.tracks
        rows,keys,_=table._object_records([obj],{'vessel':0},{obj.material:0},{obj.geometry:0},scene,portable=True)
        ref=film.FrameOracle(doc,node);_,depth,_=ref.sample(0,(959,539,960,540))
        assert .145<depth[0]<.15 and child.read_bytes()==old
        result.append((bytes(rows),bytes(keys)))
    assert result[0]==result[1]


def test_common_whole_turn_lift_keeps_unwrapped_signed_motion_and_rejects_unresolvable_spin(tmp_path):
    import section_loft_delivery as d
    parent=proof.stage(tmp_path/'moving');child=parent.parent/proof.CONTROL.name;d.edge_source(child,'live-phase')
    doc=compiler.load_graph(child);node,=compiler._reachable_shader_roots(doc);original=json.loads(node.params['scene'][0])
    # Signed winding must be preserved through zero, seams, reverse, easing and holds.
    for source in ((-900,-181,181,900), (1100,740,380,20),(-20,-380,-740,-1100)):
        obj={'transform':{'rotation':[0,0,9]},'tracks':[{'channel':'transform.rotation','keys':[
            {'tick':t,'value':[0,0,v],'interpolation':mode} for t,v,mode in zip([0,31,72,97],source,['linear','linear','smoothstep','step'])]}]}
        loft._center_rotations(obj);result=[k['value'][2] for k in obj['tracks'][0]['keys']]
        shift=source[0]-result[0];assert shift%360==0 and all(q-v==shift for q,v in zip(source,result))
        for a,b,x,y in zip(source,source[1:],result,result[1:]):
            for k in range(13):
                t=k/12
                for weight in (0.,t,t*t*(3-2*t)):
                    assert (a+(b-a)*weight)-(x+(y-x)*weight)==pytest.approx(shift,abs=1e-12)
    q=original['objects'][0];q['transform']={'rotation':[0,0,0]};q['tracks']=[{'channel':'transform.rotation','value_type':'vec3','keys':[
        {'tick':0,'value':[0,0,-1800],'interpolation':'linear'},
        {'tick':9599,'value':[0,0,1800],'interpolation':'smoothstep'}]}]
    node.params['scene']=[json.dumps(original,separators=(',',':'),sort_keys=True)]
    with pytest.raises(ValueError,match='live angular phase'):film.section_scene_inputs(doc,node)
    # Identical ten complete turns, identical easing, but enough object-space
    # precision: support shall depend on geometry/tolerance, not spin count.
    rendering=json.loads(node.params['production'][0]);rendering['rendering']['epsilon']=.0008
    node.params['production']=[json.dumps(rendering,separators=(',',':'),sort_keys=True)]
    _,_,_,admitted=film.section_scene_inputs(doc,node);z=[k['value'][2] for k in admitted['objects'][0]['tracks'][0]['keys']]
    assert z[1]-z[0]==3600


def test_live_decimal_rotation_keeps_certifiable_signed_curves_through_studio_and_film(tmp_path):
    import film_scene_table as table
    import nw20_composition
    import section_loft_delivery as d
    parent=proof.stage(tmp_path/'decimal');child=parent.parent/proof.CONTROL.name
    d.edge_source(child,'live-phase')
    doc=compiler.load_graph(child);node,=compiler._reachable_shader_roots(doc)
    editor=nw08_editor.GraphEditorSession.open(child)
    settings=json.loads(node.params['production'][0])
    settings['rendering']['epsilon']=.0001
    assert editor.set_parameter(node.node_id,'production',[json.dumps(settings)]).valid
    draw=json.loads(node.params['scene'][0]);head=draw['objects'][0]
    head['transform']={'rotation':[0,0,.1]}
    theta=math.radians(.1);x,y=-1.3*math.sin(theta),1.3*math.cos(theta)
    for shot in draw['cameras'][0]['shots']:
        shot.update(position=[x,y,.15],target=[x+.000039825748,y-.000039825748,0])
    # Positive and negative unwrapped motion, integer turn loss measurable
    # at the midpoint/quarter-point, and true smoothstep byte in the NFS1.
    for end in (900.1,720.1,720,-899.9,-719.9):
        head['tracks']=[dict(channel='transform.rotation',value_type='vec3',keys=[
            dict(tick=0,value=[0,0,.1],interpolation='step'),
            dict(tick=9599,value=[0,0,end],interpolation='smoothstep')])]
        source=json.dumps(draw)
        result=editor.set_parameter(node.node_id,'scene',[source])
        assert result.valid, result.diagnostics
        editor.save(child)
        doc=compiler.load_graph(child);node,=compiler._reachable_shader_roots(doc)
        assert json.loads(node.params['scene'][0])==draw
        data,_,_=film.admit_film(doc,node,portable_scene=True);_,_,_,scene,_,_=data
        obj=scene.objects['vessel'];track=obj.tracks['transform.rotation']
        assert tuple(k.value[2] for k in track.keys)==(.1,end)
        assert track.value_at(9599/4)[2]==pytest.approx(.1+(end-.1)*.15625)
        _,keys,_=table._object_records([obj],{'vessel':0},{obj.material:0},{obj.geometry:0},scene,portable=True)
        assert list(table.KEY.iter_unpack(keys))==[(0,0,0,loft.f32(.1),1),(9599,0,0,loft.f32(end),2)]
        rgba,depth,_=film.FrameOracle(doc,node).sample(0,(959,539,960,540))
        assert .145<depth[0]<.15 and rgba[1]>.09
        assert len(nw20_composition.read(compiler.load_graph(parent)).clips)==2

    # Decimal fallback does not bypass the geometric error bound: restore
    # the tight witness hit epsilon while keeping the same thin tube and
    # a real decimal angular motion and require the actual Studio error.
    saved=child.read_bytes()
    settings['rendering']['epsilon']=1e-5
    result=editor.set_parameter(node.node_id,'production',[json.dumps(settings)])
    assert not result.valid and any(e['code']=='invalid_geometry_precision' and
        'live angular phase' in e['message'] for e in result.diagnostics)
    editor.save(child)
    assert child.read_bytes()==saved



def _exercise_bounded_hosted_digest(tmp_path, bounded):
    from subprocess import TimeoutExpired
    from types import SimpleNamespace
    from unittest.mock import patch

    source = "a"*40
    plan = bounded.product_plan.make("workflow_dispatch", [], source, "b"*40, None)
    root = tmp_path / "hosted-controls"
    root.mkdir()
    reader, dxc = root/"reader.exe", root/"dxc.exe"
    reader.write_bytes(b"reader")
    dxc.write_bytes(b"dxc")
    event_path = root/"event.json"
    event_path.write_text('{"inputs":{}}', encoding="utf-8")

    for control in ("valid", "legacy", "local", "wrong-source", "compile-failure",
                    "wrong-helper", "expired", "drift"):
        case_root = root/control
        case_root.mkdir()
        state = SimpleNamespace(now=1000.)
        children, captures, preps = [], [], []
        triplet = (bounded.HELPER, bounded.HELPER_SHA, bounded.HELPER_SOURCE)
        hosted = control not in ("legacy", "local")

        def prepare(scratch, caps, prepared_source, *, parent):
            assert not children and not captures
            assert scratch.parent == case_root and not list(scratch.iterdir())
            assert caps == (150, 20) and prepared_source == source
            assert parent.work_end == 1580 and parent.hard_end == 1600
            preps.append(scratch)
            if control == "compile-failure":
                raise TimeoutExpired("pinned cl.exe", 120)
            helper = scratch/"nw02-predecessor"/"nw_graph_cli.exe"
            helper.parent.mkdir()
            helper.write_bytes(b"pinned x64 test witness")
            state.now = 1580. if control == "expired" else 1090.
            env = dict(zip(triplet, (str(helper), bounded.sha(helper.read_bytes()), source), strict=True))
            if control == "wrong-helper":
                env[bounded.HELPER_SHA] = "0"*64
            return env

        def stage(folder, case):
            folder.mkdir()
            graph = folder/"crop.nwgraph"
            graph.write_text(case)
            return None, None, graph

        def compile_fixture(command, **kwargs):
            package = Path(command[4])
            negative = package.name == "denied.nwp"
            assert kwargs["timeout"] == (120 if negative else 150)
            children.append(package.stem)
            if hosted:
                assert len(preps) == 1
                helper = preps[0]/"nw02-predecessor"/"nw_graph_cli.exe"
                env = kwargs["env"]
                assert (env[bounded.HELPER], env[bounded.HELPER_SHA], env[bounded.HELPER_SOURCE]) == (
                    str(helper), bounded.sha(helper.read_bytes()), source)
                assert env[bounded.runner_budget.ENV] == "1"
            elif negative:
                assert "env" not in kwargs  # Legacy negative inherits the previous environment.
            else:
                assert not any(key in kwargs["env"] for key in triplet)
            if negative:
                if control == "drift":
                    helper.write_bytes(b"substitution")
                return SimpleNamespace(returncode=1, stdout=b"section precision exceeds", stderr=b"")
            package.write_bytes(b"fixture")

        def native(_, package, tick, cap, **kwargs):
            assert len(children) == 4 and kwargs["timeout"] == 30
            assert kwargs["extent"] == bounded.EXTENT and kwargs["raw_stats"] is True
            captures.append((package.stem, tick))
            # The exact real RGB/depth/oracle comparisons are exercised below.
            return b"fixture", {}

        env = dict(GITHUB_RUN_ID="42", GITHUB_RUN_ATTEMPT="1", RUNNER_TEMP=str(case_root),
                   EVENT="workflow_dispatch", EXPECTED_SHA=source,
                   GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_SHA=source, GITHUB_EVENT_PATH=str(event_path))
        if control != "local":
            env.update(GITHUB_ACTIONS="true", NW_CI_CURRENT_BUILD_SCHEDULE="true" if hosted else "false",
                       CI_REVISION="c"*40 if control == "wrong-source" else source)
        if hosted:
            env.update(dict.fromkeys(triplet, "untrusted ambient value"))
        out = case_root/"out"
        with (patch.dict(bounded.os.environ, env, clear=True),
              patch.object(bounded.sys, "platform", "win32"),
              patch.object(bounded.product_plan, "git",
                           side_effect=lambda *argv:{("rev-parse","HEAD"):source,
                                                     ("rev-parse","HEAD^{tree}"):"b"*40}[argv]),
              patch.object(bounded.time, "monotonic", lambda:state.now),
              patch.object(bounded.runner_budget, "hosted_build_slots", return_value=4),
              patch.object(bounded.independent_builds, "prepare_shared_digest_for_checkout", side_effect=prepare),
              patch.object(bounded, "stage_case", side_effect=stage),
              patch.object(bounded.legacy, "native_frame", side_effect=native),
              patch.object(bounded.legacy, "rejected_source", return_value=(case_root/"long.nwgraph", "negative")),
              patch.object(bounded.engine_film, "common_capture_contract", return_value={}),
              patch.object(bounded, "check_frame", side_effect=lambda *args:{"tick":args[-1]}),
              patch.object(bounded, "subprocess", SimpleNamespace(
                  run=compile_fixture, STDOUT=bounded.subprocess.STDOUT,
                  CalledProcessError=bounded.subprocess.CalledProcessError, TimeoutExpired=TimeoutExpired))):
            if control in ("valid", "legacy", "local"):
                bounded.build(out, reader, dxc, plan)
                assert (out/"receipt.json").is_file()
            elif control == "compile-failure":
                with pytest.raises(TimeoutExpired, match="pinned cl.exe"):
                    bounded.build(out, reader, dxc, plan)
            else:
                error = {"wrong-source":"foreign closed-section hosted source",
                         "wrong-helper":"changed closed-section NW-02 helper",
                         "expired":"closed-section deadline",
                         "drift":"changed closed-section NW-02 helper"}[control]
                with pytest.raises(ValueError, match=error):
                    bounded.build(out, reader, dxc, plan)
            assert all(bounded.os.environ.get(key) == env.get(key) for key in triplet)
        if control in ("wrong-source", "wrong-helper", "compile-failure", "expired"):
            assert not children and not captures and not (out/"receipt.json").exists()
            assert len(preps) == (control != "wrong-source")
            assert all(scratch.is_dir() for scratch in preps)
        else:
            assert set(children[:4]) == set(bounded.CASES) and children[4:] == ["denied"]
            assert captures == [(name, tick) for name, ticks in bounded.CASES.items() for tick in ticks]
            assert len(preps) == hosted
            assert all(scratch.is_dir() == (control == "drift") for scratch in preps)
            assert (out/"receipt.json").exists() == (control != "drift")


def test_bounded_closed_section_crop_preserves_precision_rays(tmp_path):
    import struct
    import tempfile
    import section_loft_bounded as bounded
    import section_loft_delivery as d

    _exercise_bounded_hosted_digest(tmp_path, bounded)
    assert bounded.EXTENT == (96, 54)
    from ci import runner_budget
    assert runner_budget.partition_slots(1,len(bounded.CASES)) == (1,)
    assert runner_budget.partition_slots(4,len(bounded.CASES)) == (1,1,1,1)
    # Exercise real scheduling with mocked compiler work (not a DXC claim).
    import threading
    from unittest.mock import patch
    with tempfile.TemporaryDirectory() as work:
        work=Path(work)
        out=work/"out";out.mkdir()
        roots=work/"graphs";roots.mkdir()
        barrier=threading.Barrier(4,timeout=10)
        launched=[]
        def compile_fixture(command,**kwargs):
            package=Path(command[4])
            assert kwargs["env"][runner_budget.ENV]=="1"
            assert str(package.stem) in command[-1]
            launched.append(package.stem)
            barrier.wait()
            package.write_bytes(b"fixture")
        with patch.object(bounded.subprocess,"run",side_effect=compile_fixture):
            # Real stage_case may use subprocess for the CPU graph digest.
            # Stage fixture graphs independently to isolate the worker test.
            def stage_fixture(folder,case):
                folder.mkdir()
                graph=folder/"crop.nwgraph";graph.write_text(case)
                return None,None,graph
            with patch.object(bounded,"stage_case",side_effect=stage_fixture):
                result=bounded.compile_cases(roots,out,Path("dxc.exe"),lambda limit:limit,4)
        assert list(result)==list(bounded.CASES) and set(launched)==set(bounded.CASES)
    assert bounded.PIXELS == tuple((x-912,y-513) for x,y in d.EDGE_PIXELS)
    for case,ticks in d.EDGE_TICKS.items():
        full, projected, graph = bounded.stage_case(tmp_path/case, case)
        assert compiler.load_graph(graph).settings['nw05_output_width'] == '96'
        for tick in ticks:
            expected = bounded.reference_pixels(full, projected, case, tick)
            frame = bytearray(struct.pack('<4f',0,0,0,1) * (96*54))
            for (x,y),rgba in zip(bounded.PIXELS,expected,strict=True):
                struct.pack_into('<4f',frame,16*(96*y+x),*rgba)
            bounded.check_frame(bytes(frame),full,projected,case,tick)
            x,y=bounded.PIXELS[0]
            struct.pack_into('<f',frame,16*(96*y+x),expected[0][0]+.1)
            with pytest.raises(ValueError,match='Common edge mismatch'):
                bounded.check_frame(bytes(frame),full,projected,case,tick)
    p = d.product_plan.make('workflow_dispatch',[],'a'*40,'b'*40,None)
    assert p['section_loft_contract'] and not p['section_loft_proof']
    ci=(ROOT/'.github/workflows/ci.yml').read_text(encoding='utf-8')
    owner=ci.split('\n  windows-whole-film-proof:\n',1)[1]
    assert owner.index('tools/section_loft_bounded.py build') < owner.index('receipt --job windows-whole-film-proof')
    assert 'tools/section_loft_bounded.py verify' in ci
    assert 'needs.windows-whole-film-proof.outputs.bounded_loft_id' in ci
