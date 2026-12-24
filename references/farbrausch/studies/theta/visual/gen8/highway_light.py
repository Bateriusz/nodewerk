"""Stage the direct Gen8 viewport's ordinary moving fallback point light."""
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys

if __package__:
    from . import highway
else:
    import highway

PRIOR = '5c8150bb51cb34bf33eafdce50606470ef508bc722cd149266ed5b5bad02cb95'
# Inputs immediately above the selected scene Add; only the two particle
# scene groups and the material hook can execute scene jobs. Mesh branches
# do not enqueue light jobs. The sibling generation5rt is not its input.
INPUTS = ((114924,0x96),(115004,0x88),(115100,0x88),(115196,0xc3),
          (115288,0xc3),(115380,0x88),(115476,0x95),(115600,0xb0),
          (115660,0x95),(115784,0x88),(115880,0xd2))
PARTICLES = ((115196,114048,113108),(115288,114272,113164))


def check_source(raw):
    highway.load_source(raw)  # checks the exact project, gate and camera ancestry
    def hdr(o):
        return struct.unpack_from('<13I',raw,o)
    def connected(child,parent):
        x,y,w,p=hdr(child)[2:6]; a,b,c,q=hdr(parent)[2:6]
        return p==q and y+1==b and max(x,a)<min(x+w,a+c)
    highway.need(hdr(115960)[0]==0xc1 and connected(115960,116096), 'wrong direct scene')
    for o,code in INPUTS:
        highway.need(hdr(o)[0]==code and connected(o,115960),'changed direct Add input')
    for tr,particle,mesh in PARTICLES:
        highway.need((hdr(tr)[0],hdr(particle)[0],hdr(mesh)[0])==(0xc3,0xc5,0xc1)
                     and connected(particle,tr) and connected(mesh,particle),'changed particle input')
    # The source material hook is linked to a material, not a scene.
    from floor_torus import parameters
    highway.need(parameters(raw,115880,0xd2)[1]==['mat.BWStripesVFBA'],'changed material hook')


def apply(text):
    highway.need(sha256(text.encode()).hexdigest()==PRIOR,'unexpected lighting receiver')
    def parameter(key):
        line,=(r for r in text.splitlines() if r.startswith('  param '+key+' '))
        return line,json.loads(json.loads(line.split(' ',4)[4]))
    def replace(src,key,row,data):
        new='  param '+key+' '+json.dumps(json.dumps(data,sort_keys=True,separators=(',',':'),allow_nan=False))
        return src.replace(row+'\n',new+'\n',1)
    row,scene=parameter('scene'); shot,=scene['cameras'][0]['shots']
    # The source viewport uses the camera eye when no light job exists. It
    # is the same editable track, not a second fit or a frozen eye sample.
    scene['lights']=[dict(id='source_viewport_fallback',type='point',color=[120/255]*3,
                         intensity=1,range=2,position=shot['position'],position_track=shot['position_track'])]
    prod_row,prod=parameter('production')
    highway.need(prod['rendering']['shadows'] is True,'unexpected prior shadow mode')
    prod['rendering']['shadows']=False  # sole original light has flags=0
    return replace(replace(text,'scene',row,scene),'production',prod_row,prod)


if __name__=='__main__':
    check_source(Path(sys.argv[1]).read_bytes())
    print('Gen8 pinned direct viewport source light-job topology checked')
