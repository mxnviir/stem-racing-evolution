# wing1: the rear wing as the regulations allow (run 46174764457, builder e9c896b + evo_patches at a39d008)

16 builds: 12 random wing shapes (rise, sweep, camber, tip chord and thickness ratios, strut numbers) on sweep5's
layouts L00–L12, and 4 pylon edge cases (root 0.95, 0.85, 0.70, 0.50). Gallery: `GALLERY.png`. These cars were built
before the sidepod cap was dropped (`sidepod_rules.py`), so their sidepods are still capped.

## Legality: 10 of 16

| Failing check | Cars | Cause | Fix |
|---|---|---|---|
| T9.4.3 / T3.5 height (65 mm) | wg_L08, wg_L12 | a large rise (11–13 mm) on a wing set at the lowest height T9.6 allowed put the tip over 65 mm: the wing model invented a shape against a rule | **W7**: the rise is cut until the top fits, and the height is found again. Rebuilt locally: wg_L08 **legal** (rise cut 1.73 mm). |
| `rw_supported` / `attached_rwing` | wg_L00, wg_L02, wg_L09, wg_L12, wgp_L02 (0.70) | no strut landed at any root: the tip strut and the 0.8 pylon failed the generator's acceptance; 0.6 and 0.4 are refused by the strict span (they would leave about 26 mm) | under diagnosis: W9 records which rule refused each strut; reproduced locally on wg_L00 |
| T5.6 cartridge seen all round | wg_L02 | follows from the unsupported wing | — |

## The pylon cases: engine and strict referee agree

| Case (root asked) | Strict referee (T9.5.1, own supports break the span) | Engine (W4) | Verdict |
|---|---|---|---|
| 0.95 | 59.84 mm unbroken, break at y 29.9–33.7 | 59.76 mm | legal |
| 0.85 | 52.65 mm, break at y 26.3–30.1 | 52.56 mm | legal |
| 0.50 | 57.31 mm, break at y 28.7–32.5 | 57.22 mm | legal: 0.5 refused (it would leave < 50 mm), the next root that keeps 50 mm used |
| 0.70 | no support | — | illegal (row above) |

The engine is 0.09 mm on the safe side in every case (its 0.3 mm allowance).
