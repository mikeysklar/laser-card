# SPDX-FileCopyrightText: 2026 Mikey Sklar
# SPDX-License-Identifier: MIT
# usage: simulate.py render.png out.jpg angle_deg keystone blur_px flip(0/1) [card_frac_of_width]
"""Fake a handheld 4K phone photo of the burned card from the SVG render."""
import sys
import cv2
import numpy as np

src, out, angle, tilt, blur, flip = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4]), float(sys.argv[5]), sys.argv[6] == "1"
rng = np.random.default_rng(1)
im = cv2.imread(src, cv2.IMREAD_GRAYSCALE)
h = int(im.shape[1] * 54 / 85.6)
card = im[:h]
card = (255 - card)  # black card, burned marks bright
card = (card.astype(np.float32) * 0.75 + 25)  # bright metal ~215, black coating ~25
if flip:
    card = cv2.rotate(card, cv2.ROTATE_180)
W, H = 3840, 2160
ch, cw = card.shape
# card fills ~86% of the frame width, then perspective tilt + rotation
target_w = W * float(sys.argv[7]) if len(sys.argv) > 7 else W * 0.86
s = target_w / cw
c = np.array([W / 2, H / 2])
pts = np.array([[-cw / 2, -ch / 2], [cw / 2, -ch / 2], [cw / 2, ch / 2], [-cw / 2, ch / 2]]) * s
a = np.radians(angle)
R = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
pts = pts @ R.T
# keystone: shrink the top edge
pts[0, 0] += tilt * target_w; pts[1, 0] -= tilt * target_w
pts += c
M = cv2.getPerspectiveTransform(np.float32([[0, 0], [cw, 0], [cw, ch], [0, ch]]), np.float32(pts))
bg = np.full((H, W), 140, np.float32)  # gray table
frame = cv2.warpPerspective(card, M, (W, H), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_TRANSPARENT, dst=bg.copy())
# glare blob + vignette
yy, xx = np.mgrid[0:H, 0:W]
frame += 70 * np.exp(-(((xx - W * 0.6) ** 2 + (yy - H * 0.45) ** 2) / (2 * 500 ** 2)))
frame *= 1 - 0.35 * (((xx - W / 2) / W) ** 2 + ((yy - H / 2) / H) ** 2)
frame = cv2.GaussianBlur(frame, (0, 0), blur)
frame += rng.normal(0, 6, frame.shape)
cv2.imwrite(out, np.clip(frame, 0, 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 85])
print("cell px ~", round(s * 8000 / 85.6 * 0.2, 1))
