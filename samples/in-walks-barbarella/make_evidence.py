"""Regenerate the reduced-resolution storyboard and motion witnesses from the editable film.

Usage: python make_evidence.py <prepared-graph> <output-directory>
Install Pillow for this optional step. No fixture image is an input to the film.
"""
import argparse
import concurrent.futures
import pathlib
import subprocess
import sys
import tempfile
from PIL import Image, ImageDraw

config = argparse.ArgumentParser(description=__doc__)
config.add_argument('graph', type=pathlib.Path)
config.add_argument('output', type=pathlib.Path)
args = config.parse_args()
s = pathlib.Path(__file__).resolve().parent
workspace = tempfile.TemporaryDirectory()
out = pathlib.Path(workspace.name)
chap=[('The brass hinge',20.9,.12,16),('The held beat',96.8,.46,35),('An independent exit',135,.25,37),('Counterlight',160.8,.25,22)]
stills=[(1,'Night ferry'),(5.25,'Boarding light'),(8.75,'Transit'),(21.82,'Impact'),(40.5,'Comet crest'),(54.44,'First contact'),(99.5,'Held beat'),(138.65,'Before the arch'),(140.41,'Score cue: exit'),(161.95,'Counterlight'),(165.75,'Reversal'),(220,'Night register')]
def many(w,ts):
 return subprocess.run([sys.executable,str(s/'project.py'),'capture',str(args.graph),str(out),'--width',str(w),*[str(round(t*48000)) for t in ts]],check=True)
jobs=[(240,sorted({*[t for t,_ in stills],141.8}))]+[(96,[t+i*dt for i in range(n)]) for _,t,dt,n in chap]
with concurrent.futures.ThreadPoolExecutor(5) as ex:
 list(ex.map(lambda job:many(*job),[(w,ts[i:i+7]) for w,ts in jobs for i in range(0,len(ts),7)]))
print('All source frames rendered',flush=True)
d=args.output;d.mkdir(parents=True,exist_ok=True)
def frame(w,t):return Image.open(out/f'frame-{w}-{round(48000*t)}.png').convert('RGB')
sheet=Image.new('RGB',(3*240,4*156),(16,19,30));draw=ImageDraw.Draw(sheet)
for i,(t,n) in enumerate(stills):
 x=i%3*240;y=i//3*156;sheet.paste(frame(240,t),(x,y));draw.text((x+4,y+138),f'{t:6.2f}s  {n}',fill='#f2e6cd')
sheet.save(d/'storyboard.png',optimize=True)
mov=[];durs=[]
for label,t,step,n in chap:
 for i in range(n):
  t0=t+i*step;im=Image.new('RGB',(288,184),(16,19,30));im.paste(frame(96,t0).resize((288,162),Image.Resampling.NEAREST),(0,0));ImageDraw.Draw(im).text((5,166),f'{label}   {t0:.2f}s',fill='#f2e6cd');mov.append(im);durs.append(round(step*1000))
mov[0].save(d/'motion.gif',save_all=True,append_images=mov[1:],duration=durs,loop=0,disposal=2,optimize=False)
# Make the exact sample-clock milestone easy to inspect without scrubbing GIF.
exit_sheet = Image.new('RGB', (720, 156), (16, 19, 30))
exit_draw = ImageDraw.Draw(exit_sheet)
for i, (t, label) in enumerate(((138.65,'Approach'), (140.41,'Exact score cue'), (141.8,'Beyond arch'))):
    exit_sheet.paste(frame(240,t),(240*i,0))
    exit_draw.text((240*i+4,138),f'{t:.3f}s | {label}',fill='#f2e6cd')
exit_sheet.save(d/'exit-cue.png',optimize=True)
workspace.cleanup()
