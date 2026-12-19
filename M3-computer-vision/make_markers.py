"""Write markers.pdf: six markers drawn as exact vector squares, plus a 100 mm check bar.

Print at 100% / "Actual size" on matte paper, then MEASURE the check bar and the black squares.
"""
import argparse
import sys
from pathlib import Path

import cv2

import core

MM = 72 / 25.4  # PDF points per millimetre


def write_pdf(path, ops, width_mm, height_mm):
    """One-page PDF from PDF drawing operators (units: points), with Helvetica as /F1."""
    body = "\n".join(ops).encode()
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 {width_mm * MM:.3f} {height_mm * MM:.3f}]/Contents 4 0 R"
            "/Resources<</Font<</F1 5 0 R>>>>>>".encode(),
            b"<</Length %d>>\nstream\n%s\nendstream" % (len(body), body),
            b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, offs = b"%PDF-1.4\n", []
    for k, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (k, o)
    xref = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % xref
    Path(path).write_bytes(out)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", default=str(Path(__file__).with_name("config.json")))
    p.add_argument("--out", default="markers.pdf")
    a = p.parse_args()
    cfg = core.load_config(a.config)
    size = cfg["marker_size_mm"]
    if size > 70:
        sys.exit("marker_size_mm above 70 does not fit this A4 layout.")
    d = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, cfg["dictionary"]))
    n = d.markerSize + 2
    cell, ops = size / n, ["0 g"]
    for k, (name, i) in enumerate({**cfg["references"], **cfg["targets"]}.items()):
        x0, y0 = 20 + (k % 2) * 95, 205 - (k // 2) * 85   # bottom-left corner, mm
        bits = cv2.aruco.generateImageMarker(d, i, n)
        for r in range(n):
            for c in range(n):
                if bits[r, c] == 0:
                    # tiny overlap avoids hairline gaps between neighbouring cells
                    ops.append(f"{(x0 + c * cell) * MM:.4f} {(y0 + (n - 1 - r) * cell) * MM:.4f} "
                               f"{cell * MM + .02:.4f} {cell * MM + .02:.4f} re f")
        ops.append(f"BT /F1 9 Tf {x0 * MM:.2f} {(y0 - 9) * MM:.2f} Td ({name}  ID {i}) Tj ET")
    ops.append(f"{20 * MM:.4f} {13 * MM:.4f} {100 * MM:.4f} {1.5 * MM:.4f} re f")
    ops.append(f"BT /F1 9 Tf {125 * MM:.2f} {12.5 * MM:.2f} Td (must measure exactly 100 mm) Tj ET")
    write_pdf(a.out, ops, 210, 297)
    print(f"Wrote {a.out}. Markers are drawn {size:g} mm wide.")


if __name__ == "__main__":
    main()
