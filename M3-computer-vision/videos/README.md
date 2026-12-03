# Example videos

The five phone videos (tripod, markers on cardboard, moved by hand along a ruler) behind `../results/`.
Reference markers are D = 299 mm apart (centre to centre).

| Video | Test | Length |
|---|---|---|
| `Durgun_Module3.MOV` | Everything still | 15.8 s |
| `Bilinen_Hareket_Module3.MOV` | Known motion along the ruler | 40.4 s |
| `Referans_Kaybi_Module3.MOV` | A reference marker covered | 28.5 s |
| `Kat_Kaybi_Module3.MOV` | Floor markers covered | 23.6 s |
| `Hizli_Hareket_Module3.MOV` | Fast motion (portrait video) | 23.2 s |

Run one from the `M3-computer-vision` folder:

    python track.py videos/Durgun_Module3.MOV --ref-mm 299 --zero-at 1 --save-video

Results go to `trials/<trial id>/` (not committed).
