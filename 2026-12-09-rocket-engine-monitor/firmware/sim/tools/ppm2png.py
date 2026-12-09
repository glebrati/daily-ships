#!/usr/bin/env python3
"""Convert the SIL display dumps (binary PPM, P6) to PNG.

    python3 sim/tools/ppm2png.py build/lcd/*.ppm               # next to each file
    python3 sim/tools/ppm2png.py --out sim/screens build/lcd/lcd_t035.ppm
    python3 sim/tools/ppm2png.py --scale 2 --sheet sheet.png build/lcd/*.ppm

--sheet puts all inputs side by side in one image (useful for reports).
Needs pillow.
"""
from __future__ import annotations

import argparse
import os
import sys

from PIL import Image


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", help="PPM files")
    ap.add_argument("--out", help="output directory (default: next to the input)")
    ap.add_argument("--scale", type=int, default=1, help="integer upscale, nearest neighbour")
    ap.add_argument("--sheet", help="also write all inputs side by side into this PNG")
    a = ap.parse_args()

    images = []
    for path in a.inputs:
        im = Image.open(path).convert("RGB")
        if a.scale > 1:
            im = im.resize((im.width * a.scale, im.height * a.scale), Image.NEAREST)
        images.append(im)
        base = os.path.splitext(os.path.basename(path))[0] + ".png"
        out_dir = a.out if a.out else os.path.dirname(path)
        if a.out:
            os.makedirs(a.out, exist_ok=True)
        dst = os.path.join(out_dir, base)
        im.save(dst, optimize=True)
        print(dst)

    if a.sheet and images:
        gap = 8 * a.scale
        w = sum(im.width for im in images) + gap * (len(images) - 1)
        h = max(im.height for im in images)
        sheet = Image.new("RGB", (w, h), (255, 255, 255))
        x = 0
        for im in images:
            sheet.paste(im, (x, 0))
            x += im.width + gap
        sheet.save(a.sheet, optimize=True)
        print(a.sheet)
    return 0


if __name__ == "__main__":
    sys.exit(main())
