# laser-card

Store a small file on a black metal business card as a laser-burned dot grid, then read it back from a phone photo.

The encoder gzips the file, adds Reed-Solomon error correction, and lays the bits out as a punch-card style band of dots with corner fiducials, an L finder and timing tracks. The decoder finds the band in a photo, corrects perspective and rotation, samples the grid and restores the original file byte for byte.

## Setup

| | |
|---|---|
| Laser | xTool F1 Ultra (galvo), 20 W blue diode only. The fiber laser was not used. |
| Software | xTool Creative Space, opening the `.xcs` files from this repo |
| Material | Black metallic business card blank, 85.6 x 54 mm, about 0.2 mm thick |
| Process | Fill engrave that removes the black surface layer to show bright metal. Nothing is cut. |

Other lasers, cards and coatings will need their own test burn. Start from [`bluelaser_paint_testcard.xcs`](bluelaser_paint_testcard.xcs).

## Tested settings

| Setting | Value |
|---|---|
| Laser | blue, fill engrave, 1 pass |
| Power | 80% |
| Speed | 1600 mm/s |
| Density | 200 lines/cm |
| Dot pitch | 0.25 mm |
| Dot size | 80% of pitch (0.20 mm) |

### How these were picked

The settings come from one burn of the test card [`bluelaser_paint_testcard.xcs`](bluelaser_paint_testcard.xcs) (preview: [`.svg`](bluelaser_paint_testcard.svg)). Open it in xTool Creative Space to see the power, speed and density set on each patch, or regenerate it with `testcard_xcs.py`. It is laid out for the card's top-left corner at the canvas origin and set to blue laser and 0.2 mm material thickness. The speed and power range was centered on the few published 20 W blue diode numbers for black anodized cards.

![Burned test card](docs/testcard-burn.jpg)

- Grid: speed down the side (400 to 1600 mm/s), power across the top (40 to 90%). Each cell is a solid patch on the left and a 0.20 mm checkerboard on the right.
- Right column: 0.20, 0.25 and 0.30 mm dot pitch at 60%, 1000 mm/s.
- Bottom row: dot size 70/80/90% of pitch, then density 150/200/300 lines/cm.

What it showed:

- 400 to 800 mm/s at 50% and up leaves rainbow heat tint
- 40% leaves a dull gray film
- 1300 to 1600 mm/s at 70 to 90% gives clean, even silver, so 80% at 1600 mm/s
- 0.25 and 0.30 mm pitch keep dots separate; 0.20 mm looks like it bleeds together (not confirmed at photo resolution), so 0.25 mm

## Capacity

A 4.6 KB Arduino sketch gzips to about 2 KB and fits in a 69 x 19 mm band at 0.25 mm pitch, with room for a logo.

## Usage

```
pip install -r requirements.txt

python punchcard.py encode sketch.ino --logo "My Card"
python punchcard.py decode photo.jpg --debug rectified.png
```

`encode` writes a card-sized `.svg` and a ready-to-run `.xcs` for xTool Creative Space with the settings above. Override with `--pitch`, `--fill`, `--power`, `--speed`, `--density`, `--thickness`.

For the photo, fill most of the frame with the card (about 6 pixels per cell or more). Rotation, upside down and moderate tilt are handled.

## Files

| File | Purpose |
|---|---|
| `punchcard.py` | encoder and decoder |
| `testcard_xcs.py` | generates the speed x power x pitch test card `.xcs` |
| `bluelaser_paint_testcard.xcs` / `.svg` | the test card shown above |
| `tools/simulate.py` | fakes a phone photo from a high-res render, for decoder testing |
| `lato_glyphs.json` | Lato outlines for test card labels (SIL Open Font License) |

The card text uses Arial Bold and Menlo from macOS system fonts; change `LOGO_FONT` and `CAPTION_FONT` in `punchcard.py` on other systems.
