"""Study-local CPU witness of actual BWTetra source branch ordering.
No image is saved or displayed, no engine/registry/ABI changes, no native
shader execution. Python allocations are not runtime resource reservations.
"""
from hashlib import sha256
from pathlib import Path
import argparse,json,struct,sys
import numpy as np

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[0]/'canal_tetra'))
from bw_tetra import derive, prove as prove_source
from nw06_retained_image_program import read,fixed_affine,_glow_centers

N=1024
F=lambda x:struct.unpack('<f',struct.pack('<f',x))[0]


def need(ok,msg):
    if not ok:raise ValueError(msg)


def rgba15(word):
    return tuple(((word>>(8*i))&255)*128+((word>>(8*i))&255)//2 for i in range(4))


def itinerary():
    # Ordered owner/branch, logical bank movement, declared dispatch extent.
    plan=[('glow',0,'none','A',N),('affine',0,'A','B',N),
          ('glow',1,'none','A',N),('affine_add',1,'A+B','B',N),
          ('glow',2,'none','A',N),('add',2,'A+B','B',N),
          ('store',-1,'B','A+destination',N)]
    source,target='A','B'
    for k in range(9,-1,-1):
        plan.append(('mip',-1,source,target+'+destination',1<<k))
        source,target=target,source
    return tuple(plan)


def validate_plan(plan):
    need(type(plan) is tuple and plan==itinerary(),'not exact ordered source-owner schedule')


def stripe_vector(program,axis):
    """Existing source has one brush and full extent in other dimension.
    Vectorized lane-by-lane CPU counterpart of the stock packed15 kernel.
    """
    g,=program.glows;other=1-axis
    need(g.power==.5 and g.alpha==1 and g.radius[other]==0 and
         g.center[other]==g.half_size[other]==.5,'not the pinned source strand')
    before=np.broadcast_to(np.array(rgba15(program.base),np.uint32),(N,4)).copy()
    target=np.array(rgba15(g.color),np.uint32);pixels=np.arange(N,dtype=np.float32)
    for center in _glow_centers(g):
        d=np.maximum(np.abs(pixels-np.float32(center[axis])*np.float32(N))-np.float32(g.half_size[axis])*np.float32(N),np.float32(0))
        radius=np.float32(max(F(g.radius[axis]*N),1/65536))
        dist=np.float32(d*d/(radius*radius))
        active=dist<np.float32(1-1/32768)
        idx=np.rint(np.minimum(dist,np.float32(1))*np.float32(32768)).astype(np.int32)
        def gamma(n,den):
            v=(np.float32(1)-n.astype(np.float32)/np.float32(den))*np.float32(32768)
            return 2*np.clip(v.astype(np.int32),0,32767)
        a=gamma(idx>>5,1024);b=gamma((idx>>5)+1,1024)
        fade=np.where(idx<32,gamma(idx,32768),a+(((b-a)*(idx&31))>>5))
        t=(fade>>1).astype(np.uint32);inverse=np.minimum(32768-t,32767)
        out=2*((before*inverse[:,None]>>16)+(target[None,:]*t[:,None]>>16))
        before[active]=out[active]
    need(int(before.max())<=32767,'packed15 strand range')
    return before.astype(np.uint16)


def affine_row(a,row,coeff):
    u,b,d,e,x,y,border=coeff
    need(border==0,'source affine wraps')
    px=np.arange(N,dtype=np.int64)
    qx=(u*px+d*row+x)&(N*65536-1);qy=(b*px+e*row+y)&(N*65536-1)
    ix=qx>>16;iy=qy>>16;rx=(qx&65535)[:,None];ry=(qy&65535)[:,None]
    def lerp(a,b,q):
        a=a.astype(np.int64);b=b.astype(np.int64)
        return a+2*(((b-a)*(q>>1))>>16)
    top=lerp(a[iy,ix],a[iy,(ix+1)&(N-1)],rx)
    bottom=lerp(a[(iy+1)&(N-1),ix],a[(iy+1)&(N-1),(ix+1)&(N-1)],rx)
    return np.clip(lerp(top,bottom,ry),0,32767).astype(np.uint16)


def digest(arr):return sha256(arr.astype('<u2',copy=False).tobytes()).hexdigest()


def check_banks(a,b,out):
    need(a.shape==b.shape==(N,N,4) and a.dtype==b.dtype==np.dtype('uint16'),'incorrect packed15 work extent/type')
    need(out.shape==(1398101,4) and out.dtype==np.dtype('uint8'),'incorrect destination extent/type')
    need(not np.shares_memory(a,b),'logical bank alias')
    need(not any(np.shares_memory(out,x) for x in (a,b)),'output aliases packed15 work')


def execute(programs,plan,poison):
    validate_plan(plan)
    banks={name:np.empty((N,N,4),dtype=np.uint16) for name in ('A','B')}
    a,b=banks.values()
    # B is intentionally stale, not cleared to a guessed first branch.
    b.fill(poison)
    total=sum((1<<k)**2 for k in range(10,-1,-1))
    out=np.empty((total,4),dtype=np.uint8)
    check_banks(a,b,out)
    trace=[];offset=0;glow_strand_alpha=[];branch_alpha=[];branch_hashes=[];packed15_levels=[]
    for step in plan:
        name,i,src,dst,w=step
        if name=='glow':
            axis=0 if i<2 else 1;line=stripe_vector(programs[i],axis)
            if axis==0:a[:]=line[None,:,:]
            else:a[:]=line[:,None,:]
            # Actual four source lanes including independent alpha, prior to merge.
            glow_strand_alpha.append([int(line[:,3].min()),int(line[:,3].max())])
        elif name in ('affine','affine_add'):
            coeff=fixed_affine(programs[i].final_affine,N);branch_hash=sha256();alpha_min,alpha_max=32767,0
            for y in range(N):
                row=affine_row(a,y,coeff);branch_hash.update(row.astype('<u2',copy=False).tobytes())
                alpha_min=min(alpha_min,int(row[:,3].min()));alpha_max=max(alpha_max,int(row[:,3].max()))
                b[y]=row if name=='affine' else np.minimum(row.astype(np.uint32)+b[y],32767)
            branch_hashes.append(branch_hash.hexdigest());branch_alpha.append([alpha_min,alpha_max])
        elif name=='add':
            # No extra interpolation/identity affine in this actual branch.
            branch_hashes.append(digest(a));branch_alpha.append([int(a[:,:,3].min()),int(a[:,:,3].max())])
            for y in range(N):b[y]=np.minimum(a[y].astype(np.uint32)+b[y],32767)
        elif name=='store':
            # Initial destination is only the combined source, once.
            packed15_levels.append(digest(b))
            for y in range(N):out[y*N:(y+1)*N]=(b[y]>>7).astype(np.uint8)
            a[:]=b;offset=N*N
        elif name=='mip':
            source=banks[src];target=banks[dst[0]]
            need(source is not target,'mip aliased banks')
            for y in range(w):
                y2=2*y;row=(2+source[y2,:2*w:2].astype(np.uint32)+source[y2,1:2*w:2]+source[y2+1,:2*w:2]+source[y2+1,1:2*w:2])>>2
                target[y,:w]=row;out[offset+y*w:offset+(y+1)*w]=(row>>7).astype(np.uint8)
            offset+=w*w;packed15_levels.append(digest(target[:w,:w]))
        else:raise ValueError('unknown private stage')
        trace.append(step)
    need(offset==total and tuple(trace)==plan,'partial order/output')
    return out,dict(trace=trace,glow_strand_alpha=glow_strand_alpha,branch_alpha=branch_alpha,logical_bank_bytes=[a.nbytes,b.nbytes],destination_bytes=out.nbytes,branch_hashes=branch_hashes,packed15_level_hashes=packed15_levels,pixels=sum(s[-1]**2 for s in trace))


def scalar_stripe(program,axis):
    """Independent scalar source GammaCode/interpolation; specialization only
    for source .5 power, alpha1, axis-aligned original stripe coordinates.
    """
    g,=program.glows;centers=(g.center[axis],)
    if g.wrap==1 and axis==1:centers=(F(g.center[1]+1),g.center[1])
    base=rgba15(program.base);target=rgba15(g.color);rows=[]
    def gamma(i,d):return 2*max(0,min(32767,int(F(F(1-F(i/d))*32768))))
    for x in range(N):
        val=base
        for c in centers:
            delta=F(max(F(abs(F(x-F(c*N)))-F(g.half_size[axis]*N)),0));radius=max(F(g.radius[axis]*N),1/65536)
            dist=F(F(delta*delta)/F(radius*radius))
            if dist>=1-1/32768:continue
            j=round(F(dist*32768))
            if j<32:fade=gamma(j,32768)
            else:
                a,b=gamma(j>>5,1024),gamma((j>>5)+1,1024)
                fade=a+(((b-a)*(j&31))>>5)
            t=fade>>1;inv=min(32768-t,32767)
            val=tuple(2*((s*inv>>16)+(q*t>>16)) for s,q in zip(val,target,strict=True))
        rows.append(val)
    return np.asarray(rows,dtype=np.uint16)


def independent_reference(programs):
    """Materialized three separate source operands and independent scalar
    stripe/color evaluation. Source proof only; this deliberately allocates
    more CPU memory than the proposed two-bank logical schedule.
    """
    branches=[];axis=np.arange(N,dtype=np.int64)
    for i,program in enumerate(programs):
        line=scalar_stripe(program,0 if i<2 else 1)
        if i<2:
            a,b,d,e,x,y,border=fixed_affine(program.final_affine,N)
            need(border==0,'exact original wrap affine')
            q=(a*axis[None,:]+d*axis[:,None]+x)%(N*65536)
            ix=q//65536;r=(q%65536)//2
            lo=line[ix].astype(np.int32);hi=line[(ix+1)%N].astype(np.int32)
            val=lo+2*((hi-lo)*r[:,:,None]//65536)
            branches.append(np.clip(val,0,32767).astype(np.uint16))
        else:branches.append(np.broadcast_to(line[:,None,:],(N,N,4)).copy())
    # Merge once before quantization and before any mip.
    merged=np.minimum(sum(q.astype(np.uint32) for q in branches),32767).astype(np.uint16)
    out=[];levels=[];level=merged
    while True:
        levels.append(digest(level));out.append((level>>7).astype(np.uint8).reshape((-1,4)))
        if level.shape[0]==1:break
        level=((2+level[::2,::2].astype(np.uint32)+level[1::2,::2]+level[::2,1::2]+level[1::2,1::2])>>2).astype(np.uint16)
    return np.concatenate(out),branches,levels


def proof(asset):
    # Exact source branch order and independent stock branch reads first.
    prove_source(asset);programs=tuple(read(x) for x in asset['branches']);plan=itinerary()
    actual,receipt=execute(programs,plan,poison=13)
    alternate,alternate_receipt=execute(programs,plan,poison=32767)
    reference,branches,levels=independent_reference(programs)
    need(receipt['branch_hashes']==[digest(b) for b in branches] and receipt['packed15_level_hashes']==levels,'all packed15 branch/mip lanes differ before quantization')
    need(receipt==alternate_receipt,'stale B changed packed15 branch/mip or stage receipt')
    need(receipt['branch_alpha']==[[int(b[:,:,3].min()),int(b[:,:,3].max())] for b in branches], 'actual post-affine branch alpha extrema differ from materialized reference')
    need(receipt['glow_strand_alpha']==[[32764,32767]]*3 and receipt['branch_alpha']==[[32764,32767],[32763,32767],[32764,32767]],'source alpha-stage distinction changed')
    alpha_witness=branches[1][0,581].tolist();need(alpha_witness==[3876,3876,3876,32763],'actual branch1 post-affine alpha discriminator changed')
    need(np.array_equal(actual,reference) and np.array_equal(actual,alternate),'ordered two-bank and materialized reference differ or stale B leaked')
    # Order is a separate structural obligation, not just commutative final ADD equality.
    mutations=(plan[:2]+plan[4:6]+plan[2:4]+plan[6:],plan[:4]+plan[6:],plan[:6]+plan[7:],plan[:7]+plan[8:9]+plan[7:8]+plan[9:],
               plan[:1]+(('seed',0,'A+B','B',N),)+plan[2:],(('glow',1,'none','A',N),)+plan[1:],
               plan[:1]+(('affine',0,'A','A',N),)+plan[2:],(('glow',0,'none','A',N//2),)+plan[1:])
    for bad in mutations:
        try:validate_plan(bad)
        except ValueError:pass
        else:raise ValueError('non-source order/layout accepted')
    # Binding identity and physical alias negatives on NumPy views; no extra runtime semantics.
    bank=np.empty((N,N,4),dtype=np.uint16);destination=np.empty((1398101,4),dtype=np.uint8)
    alias=bank.view(np.uint8).reshape(-1)[:destination.nbytes].reshape(destination.shape)
    for wrong in ((bank,bank,destination),(bank,np.empty_like(bank),alias),(bank[:1],np.empty_like(bank[:1]),destination),(bank,np.empty_like(bank),destination[:1])):
        try:check_banks(*wrong)
        except ValueError:pass
        else:raise ValueError('wrong packed15 bank identity/extent admitted')
    source_controls=[]
    for x,y,wanted in ((376,8,(834,0,0)),(576,8,(0,2084,0)),(0,0,(0,0,32766)),(372,1,(1084,0,32128)),(374,4,(2798,0,22562))):
        lanes=[b[y,x].tolist() for b in branches]
        need(tuple(row[0] for row in lanes)==wanted,'actual source branch RGB discriminator changed')
        exact=min(sum(row[0] for row in lanes),32767)>>7
        need(actual[y*N+x,:3].tolist()==[exact]*3,'actual source output RGB')
        source_controls.append(dict(pixel=[x,y],packed15=lanes,merged_rgba8=actual[y*N+x].tolist()))
    row=source_controls[-1];need(row['merged_rgba8'][0]==198 and min(sum(q[0]>>7 for q in row['packed15']),255)==197,'prequant negative inactive')
    sat=source_controls[-2];need(sat['merged_rgba8'][0]==255 and max(q[0]>>7 for q in sat['packed15'])<255,'pair saturation inactive')
    x,y=648,0;sample=[b[y:y+2,x:x+2,0].astype(np.uint32) for b in branches]
    true=(2+np.minimum(sum(sample),32767).sum())//4
    wrong=min(sum((2+s.sum())//4 for s in sample),32767)
    need((true>>7,wrong>>7)==(254,255) and actual[N*N+(y//2)*(N//2)+x//2,0]==254,'early mip merge negative inactive')
    # Alpha is independently computed by both paths, not copied from RGB or forced opaque.
    need(all(np.any(b[:,:,3]!=b[:,:,0]) for b in branches) and all(lo<hi for lo,hi in receipt['branch_alpha']),'source branch alpha controls absent')
    need(receipt['logical_bank_bytes']==[8388608,8388608] and receipt['destination_bytes']==5592404 and receipt['pixels']==7689557 and len(receipt['trace'])==17,'logical reservation/work derivation changed')
    receipt.update(operand_controls=source_controls,branch1_alpha_min_witness=dict(pixel=[581,0],packed15=alpha_witness),early_mip_rgb=[int(true>>7),int(wrong>>7)],output_sha256=sha256(actual.tobytes()).hexdigest(),all_rgba_bytes=actual.nbytes,negative_order_cases=len(mutations),negative_bank_cases=4,scope='private neutral CPU source-operand witness, no captured image')
    return receipt

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('project',type=Path);parser.add_argument('--write',type=Path);a=parser.parse_args()
    asset=derive(a.project);need(asset==json.loads((HERE.parents[0]/'canal_tetra'/'bw_tetra.source.json').read_text(encoding='utf-8')),'actual source changed')
    result=proof(asset)
    if a.write:
        with a.write.open('x',encoding='utf-8') as out:out.write(json.dumps(result,sort_keys=True,indent=2)+'\n')
    else:need(json.loads((HERE/'proof.receipt.json').read_text(encoding='utf-8'))==json.loads(json.dumps(result)),'deterministic source-order receipt differs')
    print(json.dumps({key:result[key] for key in ('scope','output_sha256','pixels','all_rgba_bytes','negative_order_cases','negative_bank_cases','early_mip_rgb')},sort_keys=True))
