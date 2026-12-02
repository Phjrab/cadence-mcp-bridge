"""Differential amplifier outline and polarity marks drawn in the symbol view."""
# ruff: noqa: E501 -- the native symbol checker is also used by retained writer revisions.

from __future__ import annotations

from fractions import Fraction

from cadence_mcp_bridge.research_circuit import Symbol

Segment = list[list[float]]


def differential_segments(symbol: Symbol) -> list[Segment]:
    g = symbol.differential
    if g is None:
        return []
    pins = {p.port: (Fraction(p.origin.x), Fraction(p.origin.y)) for p in symbol.pins}
    roles = (g.positive, g.negative, g.output, g.supply, g.ground)
    if len(set(roles)) != 5 or set(roles) != pins.keys():
        raise ValueError("differential glyph requires exactly five distinct signal/power pins")
    left, bottom = Fraction(symbol.lower_left.x), Fraction(symbol.lower_left.y)
    right, top = Fraction(symbol.upper_right.x), Fraction(symbol.upper_right.y)
    width, height = right - left, top - bottom
    mid = (top + bottom) / 2
    pos, neg, output, supply, ground = (pins[key] for key in roles)
    if not (
        pos[0] == neg[0] == left
        and bottom < min(pos[1], neg[1]) < max(pos[1], neg[1]) < top
        and output == (right, mid)
        and supply[1] == top
        and ground[1] == bottom
        and left < supply[0] < right
        and left < ground[0] < right
    ):
        raise ValueError("differential contacts must match the amplifier body and supply sides")
    lines: list[Segment] = []

    def line(x: Fraction, y: Fraction, xx: Fraction, yy: Fraction) -> None:
        lines.append([[float(x), float(y)], [float(xx), float(yy)]])

    line(left, bottom, left, top)
    line(left, top, right, mid)
    line(left, bottom, right, mid)
    line(*supply, supply[0], top - (supply[0] - left) * height / (2 * width))
    line(*ground, ground[0], bottom + (ground[0] - left) * height / (2 * width))
    radius = Fraction(int(min(width, height, abs(pos[1] - neg[1]) * 4)), 16)
    if not radius:
        raise ValueError("symbol is too small for grid-resolved polarity marks")
    cx = left + width / 8
    for _, y in (pos, neg):
        line(cx - radius, y, cx + radius, y)
    line(cx, pos[1] - radius, cx, pos[1] + radius)
    return lines


GLYPH = r"""
procedure(gsGlyphCheck(cv lines)
 let((figs matches)
  figs=setof(s cv~>shapes s~>layerName=="device" && s~>purpose=="drawing")
  m2Require(length(figs)==length(lines))
  foreach(edge lines
   matches=setof(s figs s~>objType=="line" && (equal(s~>points edge) || equal(reverse(s~>points) edge)))
   m2Require(length(matches)==1))
  t))
"""
