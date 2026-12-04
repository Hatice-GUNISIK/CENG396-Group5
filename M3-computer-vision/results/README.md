# Module 3 demonstration runs

Five phone videos (tripod, markers on cardboard, moved by hand along a ruler), processed with
`track.py --ref-mm 299 --zero-at 1` and the `config.json` in this folder (strict size check on).
The videos themselves are not in the repository.

**These are demonstration results. Accuracy has not been validated.**

| Folder | What was filmed | What the run shows |
|---|---|---|
| `Durgun_Module3` | Everything still | 415/415 frames valid for every target; all values within ±0.05 mm |
| `Bilinen_Hareket_Module3` | Targets moved to known ruler marks | Movement up to about ±33 mm; stop values matched ruler marks read by eye from the video |
| `Referans_Kaybi_Module3` | A reference marker covered | Every target is `null` with `reference_lost` while the reference is hidden, valid again after |
| `Hizli_Hareket_Module3` | Fast back-and-forth motion | Movement up to about ±75 mm; blurred or partly visible frames are `null`, not guesses |
| `Kat_Kaybi_Module3` | Floor markers covered | Covered markers are `null` (`missing` / `size_changed`), the others stay valid |

Each folder has `plot.png` (made with `python plot.py results/<folder>`), `measurements.csv`, `measurements.jsonl`, `events.jsonl`, `metadata.json` and `summary.json`
(format described in the main README).

## Plots

Red ticks under a line are invalid frames: the value is `null` there, not 0.

### Still: `Durgun_Module3`
![Still](Durgun_Module3/plot.png)

### Known motion: `Bilinen_Hareket_Module3`
Stops at about 0, +16, 0, +32, 0, −15, 0, −31, 0 mm. Within one stop the floors differ by 1–3 mm because the
card turned slightly (about 1.3°) while it was pushed by hand.
![Known motion](Bilinen_Hareket_Module3/plot.png)

### Reference loss: `Referans_Kaybi_Module3`
![Reference loss](Referans_Kaybi_Module3/plot.png)

### Floor loss: `Kat_Kaybi_Module3`
At about 2.1 s, while BASE was being covered, the card was nudged: the floors moved 0.4–1.6 mm and stayed there.
That is a real small movement of the card, not a tracking jump.
![Floor loss](Kat_Kaybi_Module3/plot.png)

### Fast motion: `Hizli_Hareket_Module3`
Most frames during the fast moves are `null` (motion blur). The program rejects them instead of guessing,
so the line shows the stops (about −25, +68, −55, 0 mm) and few points in between.
![Fast motion](Hizli_Hareket_Module3/plot.png)

Still missing before this counts as a measurement system: agreed pass limits, a 60 s still video,
known motion with a guide channel and written ruler notes, three repeats of each test.
