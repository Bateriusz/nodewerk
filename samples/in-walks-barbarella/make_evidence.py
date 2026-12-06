"""Render ten chapter stills and short timed extracts using the normal film reference evaluator.

Run: python make_evidence.py <prepared-parent.nwgraph> <output> [--frames <cache>]
The optional cache is for resuming a long CPU render; delete it after editing a graph.
All source times are in presentation samples. Evidence is not an asset in the film.
"""
import argparse
from pathlib import Path
import tempfile
from PIL import Image, ImageDraw
import project

RATE = 48000
WIDTH = 256
# Every chapter is designed separately. The start of each extract is on its own side of a cut.
SHOTS = [
    ('01 Astrolabe',1.33,4.90), ('02 Immersion',9.40,9.33),
    ('03 The gilt leaf',21.82,21.47), ('04 Orchid lounge',40.50,40.31),
    ('05 Mercury exchange',55.04,54.29), ('06 Still life',100.60,98.61),
    ('07 The violet arcade',140.41,140.01), ('08 After the threshold',162.25,161.71),
    ('09 Last guest',181.90,181.09), ('10 The night register',220.00,219.69)
]
EDGE = [(138.65, 'Approach'), (140.41, 'At threshold'), (141.80, 'Through')]
PORTRAIT = 5.25
def tick(sec):
    return round(RATE*sec)
def samples():
    return [[tick(start)+i*6000 for i in range(8)] for _,_,start in SHOTS]
def target(cache, width, t):
    return cache/f'frame-{width}-{t}.png'
def render(graph, cache):
    times = {WIDTH: sorted({tick(t) for _,t,_ in SHOTS}
                           |{tick(t) for t,_ in EDGE}|{t for row in samples() for t in row}),
             480:[tick(PORTRAIT)]}
    for width,ticks in times.items():
        missing = [t for t in ticks if not target(cache,width,t).is_file()]
        if missing:
            project.capture(graph,cache,width,missing)
def compose(cache, output):
    output.mkdir(parents=True,exist_ok=True)
    background = '#141b20'
    def tile(w,t,label):
        with Image.open(target(cache,w,t)) as frame:
            assert frame.size == (w,w*9//16)
            pad = Image.new('RGB',(w,frame.height+22),background)
            pad.paste(frame,(0,0))
        ImageDraw.Draw(pad).text((5,pad.height-17),label,fill='#ecdec6')
        return pad
    shots=[tile(WIDTH,tick(t),f'{name}   {t:.2f} s') for name,t,_ in SHOTS]
    def contact(images,cols,name):
        tw,th=images[0].size
        out=Image.new('RGB',(tw*cols,th*((len(images)+cols-1)//cols)),background)
        for i,im in enumerate(images):out.paste(im,((i%cols)*tw,(i//cols)*th))
        out.save(output/name,optimize=True)
    contact(shots,2,'storyboard.png')
    contact([tile(WIDTH,tick(t),f'{lab}: {t:.2f} s') for t,lab in EDGE],3,'exit-cue.png')
    contact([tile(480,tick(PORTRAIT),'Source portrait | masthead / chapter 1 | 5.25 s')],1,'portrait.png')
    motion=[tile(WIDTH,t,f'{name}   {t/RATE:.3f} s') for (name,_,_),times in zip(SHOTS,samples()) for t in times]
    motion[0].save(output/'motion.webp',format='WEBP',save_all=True,append_images=motion[1:],
                   duration=125,loop=0,lossless=True,method=4)
# Same unscaled evidence raster and score ticks across the owner-played and revised graph.
# Camera, objects and lighting can all differ: these are precisely what was reauthored.
PAIR_SHOTS = ((252000,'Bridge portrait'), (1944000,'Hotel encounter'), (6739680,'Independent exit'))
def comparison(old, new, out):
    size = 240, 135
    panel = Image.new('RGB',(size[0]*2, 24 + (size[1]+24)*len(PAIR_SHOTS)),'#141b20')
    ink='#ecdec6'; draw=ImageDraw.Draw(panel)
    draw.text((6,6),'Owner-played R4',fill=ink);draw.text((size[0]+6,6),'The Night Register',fill=ink)
    for i,(t,name) in enumerate(PAIR_SHOTS):
        y=24+i*(size[1]+24)
        for col,cache in enumerate((old,new)):
            with Image.open(target(cache,size[0],t)) as im:
                if im.size!=size:raise ValueError('comparisons require matching, unscaled 240x135 renders')
                panel.paste(im,(col*size[0],y))
        draw.text((6,y+size[1]+5),f'{name} | {t/RATE:.2f} s | sample {t}',fill=ink)
    panel.save(out,optimize=True)


AFTERMATH = (("R7: before cut", 8447999), ("R7: after cut", 8448000),
             ("R6: wide aftermath", 9264000), ("R7: wide aftermath", 9264000))


def aftermath_comparison(old,new,out):
    """Use matched wide cameras and the real two sides of the action cut."""
    size = 240,135
    panel = Image.new("RGB",(2*size[0],2*(size[1]+24)),"#141b20")
    draw=ImageDraw.Draw(panel)
    for i,((caption,tick),source) in enumerate(zip(AFTERMATH,(new,new,old,new),strict=True)):
        x=(i%2)*size[0];y=(i//2)*(size[1]+24)
        with Image.open(target(source,240,tick)) as im:
            if im.size!=size:raise ValueError("aftermath witness needs unscaled frames")
            panel.paste(im,(x,y))
        draw.text((x+5,y+size[1]+4),f"{caption} | sample {tick}",fill="#ecdec6")
    panel.save(out,optimize=True)

def encode_clips(graph, output, cache):
    import subprocess
    for stem, begin, count in project.REFERENCE_CLIPS:
        ticks=project.reference_ticks(begin,count)
        width=project.REFERENCE_WIDTH
        missing=[t for t in ticks if not target(cache,width,t).is_file()]
        if missing:project.capture(graph,cache,width,missing)
        with (output/(stem+".mp4")).open("wb") as out:
            subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-f","image2pipe",
                "-vcodec","png","-framerate",str(project.REFERENCE_FPS),"-i","pipe:0","-an","-vcodec","libx264",
                "-threads","1","-pix_fmt","yuv420p","-crf","17","-preset","fast",
                "-movflags","frag_keyframe+empty_moov","-f","mp4","pipe:1"],
                input=b"".join(target(cache,width,t).read_bytes() for t in ticks),stdout=out,check=True)

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('graph',type=Path);a.add_argument('output',type=Path)
    a.add_argument('--compare-r4', type=Path, help='optional owner-played R4 prepared parent for same-score-time comparison')
    a.add_argument('--compare-r6', type=Path, help='optional exact R6 prepared parent for the aftermath witness')
    a.add_argument('--clips',action='store_true',help='also render and encode five MP4 extracts (requires ffmpeg)');a.add_argument('--frames',type=Path);args=a.parse_args()
    with tempfile.TemporaryDirectory() as work:
        cache=args.frames or Path(work);cache.mkdir(parents=True,exist_ok=True)
        render(args.graph,cache);compose(cache,args.output)
        if args.clips:encode_clips(args.graph,args.output,cache)
        if args.compare_r4:
            original = args.compare_r4.resolve()
            if project.SHA(original.read_bytes()) != 'e152701655bf410dc788d0444a3fa4ca1f2fbfb522b4e07e7ef0816c138313a2' or project.SHA((original.parent/'noctilux.nwgraph').read_bytes()) != '9e371f7009f52323d7ca9e193b182687579b8a83586006fdbfa872ec830c018c':
                raise ValueError('expected the owner-played R4 parent and picture graph')
            old = Path(work)/'original'; new=Path(work)/'candidate'; ticks=[t for t,_ in PAIR_SHOTS]
            project.capture(original,old,240,ticks);project.capture(args.graph,new,240,ticks)
            comparison(old,new,args.output/'before-after.png')

        if args.compare_r6:
            original = args.compare_r6.resolve()
            if project.SHA(original.read_bytes()) != 'a1066d2dcfc1c726de01b8d0b09d9339d5b02d1b5adda5fdb81e421edeb51c38' or project.SHA((original.parent/'last_guest.nwgraph').read_bytes()) != '51516f05d7ace0068829ec73ceedb5ca0d7bf1c2181d175b25d1f71f3af49d11':
                raise ValueError('expected the exact R6 editable aftermath baseline')
            old=Path(work)/'aftermath-original'; new=Path(work)/'aftermath-candidate'
            project.capture(original,old,240,[9264000])
            project.capture(args.graph,new,240,[8447999,8448000,9264000])
            aftermath_comparison(old,new,args.output/'aftermath-continuity.png')
