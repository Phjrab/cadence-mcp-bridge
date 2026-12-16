"""Pinned resident hierarchy used by a presentation-only revision."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Literal, Self

from pydantic import model_validator

from cadence_mcp_bridge.research_circuit import Name
from cadence_mcp_bridge.schematic_readability import SymbolFrame
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel


class ExternalMaster(VariableModel):
    """The native receiver compares the whole source cell's content hash under its lock."""

    cell: Name
    source_content_sha256: Digest
    frame: SymbolFrame
    directions: dict[Name, Literal["input", "output", "inputOutput"]]

    @model_validator(mode="after")
    def complete(self) -> Self:
        if (
            self.frame.master != f"@owned/{self.cell}/symbol"
            or not self.frame.exact_bbox
            or self.frame.evidence_sha256 is None
            or set(self.directions) != {p.terminal for p in self.frame.pins}
        ):
            raise ValueError("external symbol frame, directions and identity must agree")
        return self

    def skill_check(self, grid: str) -> str:
        """Examine the actual master and contacts in read mode before creating a view."""
        bounds = self.frame.exact_bbox
        assert bounds is not None
        pins = " ".join(
            f"list({json.dumps(pin.terminal)} {json.dumps(self.directions[pin.terminal])} "
            f"list({pin.at[0] * Decimal(grid):f} {pin.at[1] * Decimal(grid):f}))"
            for pin in self.frame.pins
        )
        return (
            f"gsExternal({json.dumps(self.cell)} list(list({bounds[0]} {bounds[1]}) "
            f"list({bounds[2]} {bounds[3]})) list({pins}))"
        )


EXTERNAL_CHECK = """
procedure(gsExternal(name box pins)
 let((cv term real expected)
  cv=m2Require(dbOpenCellViewByType("@DESIGN_LIBRARY@" name "symbol" "" "r"))
  m2Require(cv~>mode=="r" && cv~>cellName==name)
  real=cv~>bBox
  foreach(pair list(list(lowerLeft(real) car(box)) list(upperRight(real) cadr(box)))
   expected=cadr(pair)
   m2Require(abs(xCoord(car(pair))-xCoord(expected))<=1e-9 &&
             abs(yCoord(car(pair))-yCoord(expected))<=1e-9))
  m2Require(length(cv~>terminals)==length(pins))
  foreach(row pins
   term=m2Require(car(setof(v cv~>terminals v~>name==car(row))))
   m2Require(term~>direction==cadr(row) && length(term~>pins)==1)
   m2Require(length(car(term~>pins)~>figs)==1)
   m2Require(equal(centerBox(car(car(term~>pins)~>figs)~>bBox) nth(2 row))))
  m2Require(dbClose(cv)) t))
"""
