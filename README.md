# laser-card

Store a small file on a black metal business card as a laser-burned dot grid, then read it back from a phone photo.

![Card v2: a 4662 B Arduino sketch burned with the fiber laser](docs/card-v2.jpg)

This card holds `qtpy_flash_metro407.ino`, a 4662 B Arduino sketch. The photo above is a real phone shot, and it decodes byte for byte:

```
$ python card2.py decode docs/card-v2.jpg
found      24 fiducials (bright marks), ~5.2 px per cell
corrected  53 bytes across 20 RS blocks (could fix up to 1540)
wrote      qtpy_flash_metro407.ino (4662 B, CRC ok)
```

| Photo of the card | Pixels per cell | Wrong bits | Bytes corrected |
|---|---|---|---|
| Phone original, 5712 px wide | 12.3 | 0.07% | 28 of 1540 possible |
| Photos app preview, 2048 px wide | 4.4 | 0.27% | 107 of 1540 possible |

The encoder gzips the file, adds Reed-Solomon error correction and lays the bits out as six tiles of dots, each with its own four corner fiducials. The decoder finds the fiducials, lines up each tile from its own four, samples every cell and restores the file.

## Setup

| | |
|---|---|
| Laser | xTool F1 Ultra (galvo). Card v2 uses the 1064 nm fiber laser, card v1 the 20 W blue diode. |
| Software | xTool Creative Space, opening the `.xcs` files from this repo |
| Material | xTool black metal business card, 85.6 x 54 mm, 0.2 mm, black painted aluminum |
| Process | Fill engrave that removes the black paint to show bright metal. Nothing is cut. |

Other lasers, cards and coatings will need their own test burn. The test cards below are the place to start.

## Usage

```
pip install -r requirements.txt

python card2.py encode sketch.ino          # sketch.v2.punchcard.svg + .xcs
python card2.py decode photo.jpg
```

`encode` writes a card-sized `.svg` and a ready-to-run `.xcs` with the fiber settings below. Spare space on the card becomes extra error correction: a 2 KB gzipped file leaves each RS block able to fix 30% bad bytes. The card holds up to about 4.7 KB of gzipped data, with less error correction the fuller it gets.

For the photo, fill most of the frame with the card, hold it flat and avoid glare on the dots. Rotation, upside down and moderate tilt are handled. iPhone photos are HEIC: `sips -s format jpeg photo.heic --out photo.jpg`.

## Settings (card v2)

| Setting | Value |
|---|---|
| Laser | fiber, fill engrave, 1 pass |
| Power | 70% |
| Speed | 2000 mm/s |
| Density | 200 lines/cm |
| Frequency | 30 kHz |
| Dot pitch | 0.20 mm |
| Dot size | 0.070 mm (35% of pitch) |

Power, speed and frequency are xTool's own fiber preset for this card.

## What the test burns showed

### 1. Blue diode test card

![Blue laser test card](docs/testcard-burn.jpg)

[`bluelaser_paint_testcard.xcs`](bluelaser_paint_testcard.xcs): speed down the side (400 to 1600 mm/s), power across the top (40 to 90%), each cell a solid patch and a 0.20 mm checkerboard. Right column: 0.20, 0.25 and 0.30 mm pitch. Bottom row: dot size and density.

- 400 to 800 mm/s at 50% and up leaves rainbow heat tint
- 40% leaves a dull gray film
- 1300 to 1600 mm/s at 70 to 90% gives clean silver, so 80% at 1600 mm/s
- the wider blue spot and heat flare grow small dots, so card v1 uses 0.25 mm pitch

### 2. Fiber test card

![Fiber laser test card](docs/fiber-testcard.jpg)

[`fiber_testcard.xcs`](fiber_testcard.xcs): power 50 to 90% across, speed 1000 to 3000 mm/s down, which is xTool's own test range for this card. Each cell is a solid patch, then random dots at 0.20 and 0.15 mm pitch. Bottom row at 70% / 2000 mm/s: density 150, 200, 300 lines/cm on 0.15 mm dots, then 0.12 and 0.10 mm pitch.

- No flame or heat spread: the fiber spot is 0.03 mm against the blue's 0.08 x 0.1 mm
- Dots come out clean across the whole matrix, so the setting barely matters for dots
- Solid patches show scan stripes at 3000 mm/s, so 70% at 2000 mm/s is a safe pick
- Density makes no visible difference
- 0.12 and 0.10 mm pitch blur to gray texture in a phone photo
- Dots burn about 0.03 mm bigger than drawn (50% of 0.15 mm came out near 70%)

### 3. Fiber dot-size strip

![Fiber dot-size strip](docs/fiber-strip.jpg)

[`fiber_strip.xcs`](fiber_strip.xcs): six patches of seeded random data, each with corner fiducials, so `python fiber_strip.py measure photo.jpg` scores the photo against the known bits.

| Pitch (mm) | Dot (mm) | Bit errors | Isolated gap open |
|---|---|---|---|
| 0.15 | 0.052 | 2.9% | 48% |
| 0.15 | 0.068 | 0.3% | 46% |
| 0.18 | 0.063 | 0.2% | 71% |
| 0.18 | 0.081 | 0.0% | 69% |
| **0.20** | **0.070** | **0.0%** | **87%** |
| 0.20 | 0.090 | 0.1% | 69% |

"Isolated gap open" is how clear an unburned cell stays when all four neighbors are burned: 100% is as clear as open card.

- 0.20 mm pitch with 0.070 mm dots read perfectly and has the most margin
- Smaller drawn dots read better, because the burn grows them
- Aligning the whole card from one set of corners gave up to 21% errors: the card is not perfectly flat and the lens bends the image. Aligning each 20 x 15 mm patch from its own four fiducials brought every patch under 3%. That is why card v2 uses six tiles.

## Resolution

| | |
|---|---|
| Fiber laser, clean dots | 0.15 mm pitch |
| Phone photo, reliable read | about 5 pixels per cell or more |
| Smallest that decoded | 4.4 px per cell (2048 px preview of the card) |
| Blue laser (card v1) | 0.25 mm pitch |

At 0.20 mm pitch the phone, not the laser, sets the limit.

## Card v1 (blue laser)

`punchcard.py` is the first version: one band at 0.25 mm pitch with a finder pattern and timing tracks, burned with the blue laser at 80%, 1600 mm/s, 200 lines/cm.

```
python punchcard.py encode sketch.ino --logo "My Card"
python punchcard.py decode photo.jpg --debug rectified.png
```

## Files

| File | Purpose |
|---|---|
| `card2.py` | card v2 encoder and decoder (fiber, six tiles) |
| `punchcard.py` | card v1 encoder and decoder (blue, one band); shared helpers |
| `testcard_xcs.py` | writes `.xcs` jobs, blue or fiber; generates the blue test card |
| `fiber_testcard.py` | generates the fiber power x speed test card |
| `fiber_strip.py` | fiber dot-size strip: `make` and `measure` |
| `dotsize_strip.py` | blue dot-size strip; its `measure` code is shared by all strips |
| `inkjet_strip.py` | the same strip as a 600 dpi inkjet print (`inkjet_strip.pdf`), not yet tested |
| `tools/simulate.py` | fakes a phone photo from a high-res render, for decoder testing |
| `lato_glyphs.json` | Lato outlines for test card labels (SIL Open Font License) |

The card text uses Arial Bold and Menlo from macOS system fonts; change `LOGO_FONT` and `CAPTION_FONT` in `punchcard.py` on other systems.
