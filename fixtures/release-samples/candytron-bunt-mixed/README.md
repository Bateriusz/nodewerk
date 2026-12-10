# Candytron Bunt: ordinary mixed-film diagnostic

This editable integration fixture uses the actual Bunt graph from
`samples/candytron-opening/bunt.nwgraph`, an unchanged literal copy of
`joint-material-layers/stock.nwgraph`, and one declared edited Bunt control.
The ordinary whole-film exporter creates one package, output, score clock and
compositor. It initializes A and B once each; A's return reuses A's bank.

| Cue | Absolute half-open interval | Child-local start |
| --- | --- | ---: |
| A actual opening | [0,174542) | 0 |
| Unchanged SDF | [174542,175542) | 0 |
| B edited control | [175542,176542) | 40000 |
| A return | [176542,216542) | 30000 |

B changes only box pre-scale X to -.875 and the first GlowRect center X to
.625. The two generated input banks remain separate even where resource
names, shapes and compiled shader blobs coincide. The marker score is the
existing release fixture's neutral sine marker with duration 216542; this
does not reconstruct the Candytron soundtrack. There are no titles or coda.

Open `candytron-bunt-mixed.nwgraph` in Studio or export it with the ordinary
`nodewerkc export` command. Mixed raster films require 1920x1080. The portable
tests establish source selection, typed relocation and package acceptance;
native rendering, nineteen-frame direct/linked comparison and visual
disposition are separate checks whose actual results must be recorded.

The Bunt source data is by Farbrausch and contributors, under
[CC BY 3.0](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE).
The pinned project is `genthree/data/candytron_final_064.csl`. This reconstruction
uses new polygon contours for `030` instead of Arial, source-derived GPU
recipes and a centered 4:3 viewport. See the opening sample README for the
source conversion details and declared visual differences.
