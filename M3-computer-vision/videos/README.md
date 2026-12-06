# Example videos

The five phone videos (tripod, markers on cardboard, moved by hand along a ruler) behind `../results/`.
Reference markers are D = 299 mm apart (centre to centre).

GitHub does not play video files in the browser, so each test has a small GIF preview below
(made from the program's annotated output, 3–4 frames per second; it shows each marker's acceleration in m/s² and its position in mm). Click **Download** to get the original video.

| Video | Test | Length |
|---|---|---|
| `Durgun_Module3.MOV` | Everything still | 15.8 s |
| `Bilinen_Hareket_Module3.MOV` | Known motion along the ruler | 40.4 s |
| `Referans_Kaybi_Module3.MOV` | A reference marker covered | 28.5 s |
| `Kat_Kaybi_Module3.MOV` | Floor markers covered | 23.6 s |
| `Hizli_Hareket_Module3.MOV` | Fast motion (portrait video) | 23.2 s |

## Still: Durgun_Module3 ([Download](https://github.com/Hatice-GUNISIK/CENG396-Group5/raw/STRATA/M3-computer-vision/videos/Durgun_Module3.MOV))

![Still](previews/Durgun_Module3.gif)

## Known motion: Bilinen_Hareket_Module3 ([Download](https://github.com/Hatice-GUNISIK/CENG396-Group5/raw/STRATA/M3-computer-vision/videos/Bilinen_Hareket_Module3.MOV))

![Known motion](previews/Bilinen_Hareket_Module3.gif)

## Reference loss: Referans_Kaybi_Module3 ([Download](https://github.com/Hatice-GUNISIK/CENG396-Group5/raw/STRATA/M3-computer-vision/videos/Referans_Kaybi_Module3.MOV))

![Reference loss](previews/Referans_Kaybi_Module3.gif)

## Floor loss: Kat_Kaybi_Module3 ([Download](https://github.com/Hatice-GUNISIK/CENG396-Group5/raw/STRATA/M3-computer-vision/videos/Kat_Kaybi_Module3.MOV))

![Floor loss](previews/Kat_Kaybi_Module3.gif)

## Fast motion: Hizli_Hareket_Module3 ([Download](https://github.com/Hatice-GUNISIK/CENG396-Group5/raw/STRATA/M3-computer-vision/videos/Hizli_Hareket_Module3.MOV))

<img src="previews/Hizli_Hareket_Module3.gif" alt="Fast motion" width="360">

## Run one yourself

From the `M3-computer-vision` folder:

    python track.py videos/Durgun_Module3.MOV --ref-mm 299 --zero-at 1 --save-video

or all five at once, with plots:

    ./make_annotated.sh

Results go to `trials/<trial id>/` (not committed).
