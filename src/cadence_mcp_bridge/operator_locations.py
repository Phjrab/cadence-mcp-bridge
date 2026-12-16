"""Validated locations owned by a pinned operator context, never by an MCP request."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated

from pydantic import AfterValidator

if TYPE_CHECKING:
    from cadence_mcp_bridge.runtime_context import ExecutionContext


def vm_directory(path: str) -> str:
    """Keep path bytes canonical and safe across fixed guest, library map and tool inputs."""
    if (
        not isinstance(path, str)
        or not re.fullmatch(r"/[a-zA-Z0-9_./-]{1,511}", path)
        or any(part in {"", ".", ".."} for part in path.split("/")[1:])
    ):
        raise ValueError("canonical absolute VM directory required")
    return path


def work_from_managed(managed_root: str) -> str:
    if not managed_root or not managed_root.endswith("/.cadence_mcp"):
        raise ValueError("managed root requires the registered workspace")
    return vm_directory(managed_root.removesuffix("/.cadence_mcp"))


def design_library_name(value: str | None) -> str:
    if not value:
        raise ValueError("design_library required in the operator context")
    if not re.fullmatch(r"[a-zA-Z][A-Za-z0-9_]{0,63}", value) or value.casefold() in {
        "mcp_grel_work",
        "basic",
        "analoglib",
        "cdsdeftechlib",
    }:
        raise ValueError("invalid or reserved design_library")
    return value


DesignLibrary = Annotated[str, AfterValidator(design_library_name)]


@dataclass(frozen=True)
class DesignLocation:
    workspace_root: str
    design_library: str

    def __post_init__(self) -> None:
        vm_directory(self.workspace_root)
        design_library_name(self.design_library)
        vm_directory(self.library_path)

    @property
    def library_path(self) -> str:
        return self.workspace_root + "/" + self.design_library

    @classmethod
    def from_context(cls, ctx: ExecutionContext, seed_cell: str) -> DesignLocation:
        paths = ctx.contracts.environment.paths
        if paths.workspace_root != work_from_managed(ctx.transport.remote_root) or (
            ctx.transport.remote_root != paths.managed_root
        ):
            raise ValueError("schematic workspace and operator transport disagree")
        name = ctx.binding.design_library
        if name is None:
            # Older bindings may already identify the exact registered schematic.
            # No first-library or environment fallback is permitted.
            candidates = {
                design.binding.library
                for design in ctx.contracts.designs.designs
                if design.binding.cell == seed_cell and design.binding.view == "schematic"
            }
            if len(candidates) == 1:
                name = candidates.pop()
        return cls(paths.workspace_root, design_library_name(name))


def vm_user(value: str) -> str:
    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_-]{0,63}", value):
        raise ValueError("invalid operator VM user")
    return value
