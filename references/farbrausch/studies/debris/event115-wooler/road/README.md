# Event115 original additional tower cohorts and hidden road surfaces

A continuation of the [previously reviewed moving tower wall study](../TOWER-PANELS.md).
Original fr-041 Debris by theunitedstatesofamerica/fiver2 and Farbrausch,
[pinned author visual projects](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). No original
media, executable, source bitmap, video or soundtrack redistributed.

Both original visual projects agree on two independent original tower
branches 2232→2222→2204 and 2232→2223→2205, both reaching 2081→2079
→2077→2074→2073→2071→2069→13635→13633→13629→13623→13600→13588→13574.
The chosen primitive is the exact previously measured original closed
13574, 16×6.5×3.5, with actual flag5 (crease/bottom-Y). Six vertical
source repeats are followed by donor scale1.25, actual 2071 scale1.5,
source 2073×4 step (+64,0,+16) and 2074×2 scale (1.125,1.125,1)
and step (+32,0,+80), identity first. The distinct parent 2222 uses
-.25 turns Y and offset (-160,.125,16); 2223 uses .20000000298023224
turns Y and (+100,.125,116). Both follow 2234 +9 source X, 2491
+48 source X and actual source owner 2493 -128*q X motion. These are
96 separately authored actual tower panel occurrences, not duplicating
the earlier 36 panels at their old coordinates. The original source
material30319 remains the existing matte receiver-only adaptation;
no original texture/UV/shadow equivalence is claimed.

The separate actual road path 2231→2226 (scale4)→2208→13497
uses the previously documented original four upward-facing one-sided
source road surfaces, original noncaster flag and same X owner motion.
Stock finite-patches now admits these actual four Y=0 quads (32 world
units per side), no visible enclosing solid, no static receiver
relaxation or new shared operator. Source road is intentionally **not
claimed as a visible improvement**: five 780-ray sampled source camera
views showed no direct road contribution. It remains editable authentic
source geometry and actual primary-side/caster controls are measured.

Exact previous source leaf SHA256 c2ae1d306a54b7c5dc9279fc8dc2ff312d11313eb20a5bb53e5cf7c020c41c64
is archived on the prior public Draft. All old 60 object records,
two lights, six-key Mode35 camera, and prior materials remain exact;
new leaf 160 objects, only bounds broadened for actual geometry;
the source crop/local duration remains 352549. Stock CLI validates 32
nodes. Independent original source matrices match all 768 new tower
corners at five times within 1.898e-15 world units. Four road centers
match exact stock X motion; phase comparison over 352549 ticks is
2.874e-6. Twenty direct front hits, twenty back misses, twenty point
caster exclusions and twenty former misses at true road centers.
Eight actual FHD new tower occluder rays at quarter/middle/three-quarter/
last time witnesses, all nearer than the previous leaf; all seven
old reviewed tower witnesses remain exactly equal in owner, depth and RGB.
Actual Studio transform edit, Undo, save/reopen passed; three-profile
stock cropped source link passes three roles, 26336 B scratch, 13 frame
operations each, existing finite-patch marker. No original-frame parity,
native DXIL, RTX, new source beat coverage or FINAL.

The authentic source visible additive Grid/sky, original texture response,
other tower/house meshes, trim and alternate material layers remain absent.
The changed leaf is used by the same selected Event115 master cut;
historical earlier whole-film evidence retains its original source tuple.

Reproduce with authorized visual source held locally:
```sh
study=references/farbrausch/studies/debris/event115-wooler/road
git show d32d2b75f47ddbeed2e6ed942c5c91e4f4e7495c:samples/debris-village-study/wooler-115.nwgraph >/tmp/wooler-prior.nwgraph
python -B "$study/extra_towers.py" --repo "$PWD" --inputs /path/to/visual-projects --base /tmp/wooler-prior.nwgraph --out /tmp/scene-115-road-towers.nwgraph
cmp "$study/wooler-road-towers.nwgraph" /tmp/scene-115-road-towers.nwgraph
python -B "$study/check.py" --repo "$PWD" --inputs /path/to/visual-projects --graph "$study/wooler-road-towers.nwgraph" --prior /tmp/wooler-prior.nwgraph
python -B tools/nodewerkc.py validate "$study/wooler-road-towers.nwgraph"
```
