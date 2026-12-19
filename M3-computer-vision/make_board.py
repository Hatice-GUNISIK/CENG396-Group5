"""Write board.pdf: a chessboard for lens calibration (calibrate.py), drawn as exact vector squares.

Default: 9 x 6 inner corners (10 x 7 squares of 25 mm) on A4 landscape. Print at 100% / "Actual
size" on matte paper, glue it FLAT on a stiff board, then measure 10 squares along the long side and
give the square size to calibrate.py (--square-mm). The square size does not change the camera
matrix or distortion, but a bent or wavy board does.
"""
import argparse
import sys
from pathlib import Path

import lens
from core import SetupError
from make_markers import MM, write_pdf

PAGES = {"a4": (297, 210), "a3": (420, 297), "letter": (279.4, 215.9)}   # landscape, mm
MARGIN_MM = 12          # white border the board finder needs, and the printer's margin


def board_ops(cols, rows, square_mm, page_mm):
    """PDF operators for the board centred on the page, plus a label. Raises if it does not fit."""
    lens.check_board(cols, rows, square_mm)
    w, h = lens.board_outer_mm(cols, rows, square_mm)
    pw, ph = page_mm
    if w + 2 * MARGIN_MM > pw or h + 2 * MARGIN_MM + 8 > ph:
        raise SetupError(f"A {w:g} x {h:g} mm board does not fit on a {pw:g} x {ph:g} mm page with margins. "
                         "Use smaller squares or a bigger page.")
    x0, top = (pw - w) / 2, (ph + h) / 2 + 4                 # top-left of the board, mm from the bottom
    ops = ["0 g"]
    for x, y in lens.board_squares(cols, rows, square_mm):  # y is measured downwards on the board
        ops.append(f"{(x0 + x) * MM:.4f} {(top - y - square_mm) * MM:.4f} "
                   f"{square_mm * MM + .02:.4f} {square_mm * MM + .02:.4f} re f")
    label = (f"{cols} x {rows} inner corners, squares {square_mm:g} mm: {cols + 1} squares must measure "
             f"{(cols + 1) * square_mm:g} mm.  calibrate.py --cols {cols} --rows {rows} --square-mm {square_mm:g}")
    ops.append(f"BT /F1 9 Tf {x0 * MM:.2f} {(top - h - 9) * MM:.2f} Td ({label}) Tj ET")
    return ops


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cols", type=int, default=9, help="inner corners along the board (default 9)")
    p.add_argument("--rows", type=int, default=6, help="inner corners across the board (default 6)")
    p.add_argument("--square-mm", type=float, default=25.0, help="square size (default 25)")
    p.add_argument("--page", choices=sorted(PAGES), default="a4", help="paper, landscape (default a4)")
    p.add_argument("--out", default="board.pdf")
    a = p.parse_args(argv)
    page = PAGES[a.page]
    try:
        ops = board_ops(a.cols, a.rows, a.square_mm, page)
    except SetupError as e:
        print("STOPPED:", e, file=sys.stderr)
        return 1
    write_pdf(a.out, ops, *page)
    print(f"Wrote {a.out}: {a.cols} x {a.rows} inner corners, {a.square_mm:g} mm squares, {a.page.upper()} landscape.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
