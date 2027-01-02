"""Compare an ordinary Virtuoso session inventory with the retained OA revision."""

from typing import Annotated, Literal

from pydantic import Field, ValidationError

from cadence_mcp_bridge.variable_contracts import BindingName, Digest, VariableModel


class OrdinaryInventory(VariableModel):
    """Operator observation after resolving includes in the user's normal session."""

    session: Literal["ordinary"]
    revision_sha256: Digest
    library: BindingName
    resolved_paths: list[Annotated[str, Field(min_length=1, max_length=1024)]] = Field(
        max_length=32
    )
    views: list[
        Annotated[str, Field(pattern=r"^[A-Za-z_][\w#!-]{0,63}/(schematic|symbol|layout)$")]
    ] = Field(max_length=512)


class Visibility(VariableModel):
    library: str
    status: Literal["visible", "unregistered", "conflict", "missing_views", "unverified"]
    required_views: list[str]
    missing_views: list[str] | None = None
    guidance: str | None = None


def check_visibility(
    library: str,
    directory: str,
    views: set[str],
    revision: str,
    observation: object,
) -> Visibility:
    """Project a path-free result. A job-local reopen is insufficient evidence."""
    report = Visibility(
        library=library,
        status="unverified",
        required_views=sorted(views),
        guidance="Check this revision with ddGetObj in the user's ordinary Virtuoso session. "
        "Compare the library directory and every required cell/view. If absent, request approval "
        "before adding DEFINE <library> <persistent OA directory> to the active cds.lib.",
    )
    try:
        inventory = OrdinaryInventory.model_validate(observation)
    except ValidationError:
        return report
    if inventory.library != library or revision != inventory.revision_sha256 or not views:
        return report
    if not inventory.resolved_paths:
        return report.model_copy(
            update=dict(
                status="unregistered",
                guidance=f"With user approval, add DEFINE {library} <persistent OA directory> "
                "in the ordinary session's Library Path Editor. Preserve includes, refresh the "
                "Library Manager and verify every cell/view.",
            )
        )
    if set(inventory.resolved_paths) != {directory}:
        return report.model_copy(
            update=dict(
                status="conflict",
                guidance="Preserve the existing mapping. Review the active "
                "cds.lib and includes with the user. Choose a new library name.",
            )
        )
    missing = sorted(views - set(inventory.views))
    return Visibility(
        library=library,
        required_views=sorted(views),
        missing_views=missing,
        status="missing_views" if missing else "visible",
        guidance="Refresh Library Manager and inspect the missing views in the "
        "persistent OA library. Preserve earlier revisions."
        if missing
        else None,
    )
