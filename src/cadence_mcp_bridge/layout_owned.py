"""Pure planning on an agent's own inventory. Every revision is rebuilt on an empty copy."""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import Field, TypeAdapter, model_validator

from cadence_mcp_bridge.layout_models import DBU, LayoutBBox, PositiveDBU
from cadence_mcp_bridge.layout_rules import LayoutRulePack
from cadence_mcp_bridge.layout_v2_models import SchematicCDF
from cadence_mcp_bridge.variable_contracts import BindingName, LogicalId, VariableModel

Point = tuple[DBU, DBU]
Box = tuple[DBU, DBU, DBU, DBU]
Points = Annotated[tuple[Point, ...], Field(min_length=2, max_length=64)]
_BOX: TypeAdapter[Box] = TypeAdapter(Box)


def _positive(box: Box) -> None:
    if box[0] >= box[2] or box[1] >= box[3]:
        raise ValueError("owned_positive_area_required")


def _coords(b: LayoutBBox) -> Box:
    return b.lower_left.x, b.lower_left.y, b.upper_right.x, b.upper_right.y


class Layer(VariableModel):
    layer: BindingName
    purpose: BindingName
    label_purpose: BindingName | None = None
    minimum_width: PositiveDBU


class ViaSpec(VariableModel):
    variant: LogicalId
    definition: BindingName
    lower: BindingName
    upper: BindingName
    box: Box


class DeviceSpec(VariableModel):
    variant: LogicalId
    instance: BindingName
    box: Box
    cdf: SchematicCDF | None = None  # Abstract synthetic placements can omit this.


class Catalog(VariableModel):
    """Frozen operator projection. Never a model-supplied parameter."""

    dbu_per_um: Annotated[int, Field(gt=0, le=1_000_000_000)]
    grid: PositiveDBU
    layers: Annotated[tuple[Layer, ...], Field(min_length=1, max_length=32)]
    pins: Annotated[tuple[BindingName, ...], Field(max_length=128)] = ()
    vias: Annotated[tuple[ViaSpec, ...], Field(max_length=128)] = ()
    devices: Annotated[tuple[DeviceSpec, ...], Field(max_length=128)] = ()

    @model_validator(mode="after")
    def unique(self) -> Self:
        layers = {row.layer for row in self.layers}
        if (
            len(layers) != len(self.layers)
            or len(set(self.pins)) != len(self.pins)
            or len({v.definition for v in self.vias}) != len(self.vias)
            or len({v.variant for v in self.vias}) != len(self.vias)
            or len({d.variant for d in self.devices}) != len(self.devices)
        ):
            raise ValueError("owned_ambiguous_catalog")
        for via in self.vias:
            if via.lower == via.upper or not {via.lower, via.upper} <= layers:
                raise ValueError("owned_via_layers")
        entries: tuple[ViaSpec | DeviceSpec, ...] = (*self.vias, *self.devices)
        for spec in entries:
            _positive(spec.box)
            if any(x % self.grid for x in spec.box):
                raise ValueError("owned_off_grid")
        names: dict[str, str] = {}
        for d in self.devices:
            if d.cdf:
                key = d.cdf.schematic_instance_id
                if (
                    d.cdf.schematic_name != d.instance
                    or _coords(d.cdf.bbox_dbu) != d.box
                    or names.setdefault(key, d.instance) != d.instance
                ):
                    raise ValueError("owned_device_identity")
        if len(set(names.values())) != len(names):
            raise ValueError("owned_device_identity")
        return self

    def check_pack(self, pack: LayoutRulePack) -> None:
        """Call with the operator's independently digest-checked pack before native work."""
        obs = pack.observed
        if (self.dbu_per_um, self.grid) != (obs.dbu_per_um, obs.grid_dbu):
            raise ValueError("owned_pack_scale")
        pairs = {(lpp.layer, lpp.purpose) for lpp in obs.layers}
        for layer in self.layers:
            pair = (layer.layer, layer.purpose)
            if (
                pair not in pairs
                or pack.minimum_width_dbu(pair) != layer.minimum_width
                or layer.label_purpose is not None
                and (layer.layer, layer.label_purpose) not in pairs
            ):
                raise ValueError("owned_pack_layer")
        for v in self.vias:
            if not any(
                o.via_id == v.variant
                and o.definition == v.definition
                and o.lower.layer == v.lower
                and o.lower.purpose == self.layer(v.lower).purpose
                and o.upper.layer == v.upper
                and o.upper.purpose == self.layer(v.upper).purpose
                and _coords(o.bbox_dbu) == v.box
                for o in obs.vias
            ):
                raise ValueError("owned_pack_via")
        if any(d.cdf is None or d.cdf.master not in obs.pcells for d in self.devices):
            raise ValueError("owned_pack_pcell")

    def layer(self, name: str) -> Layer:
        for row in self.layers:
            if row.layer == name:
                return row
        raise ValueError("owned_unregistered_layer")

    def device(self, variant: str) -> DeviceSpec:
        for row in self.devices:
            if row.variant == variant:
                return row
        raise ValueError("owned_unregistered_device")

    def via(self, variant: str) -> ViaSpec:
        for row in self.vias:
            if row.variant == variant:
                return row
        raise ValueError("owned_unregistered_via")


class Rect(VariableModel):
    kind: Literal["rect"] = "rect"
    object_id: LogicalId
    layer: BindingName
    box: Box

    @model_validator(mode="after")
    def positive(self) -> Self:
        _positive(self.box)
        return self


class Path(VariableModel):
    kind: Literal["path"] = "path"
    object_id: LogicalId
    layer: BindingName
    width: PositiveDBU
    points: Points

    @model_validator(mode="after")
    def manhattan(self) -> Self:
        horizontal = None
        for a, b in zip(self.points[:-1], self.points[1:], strict=True):
            if (a[0] == b[0]) == (a[1] == b[1]) or horizontal == (a[1] == b[1]):
                raise ValueError("owned_manhattan_required")
            horizontal = a[1] == b[1]
        if self.width % 2:
            raise ValueError("owned_half_width_off_grid")
        return self


class Label(VariableModel):
    kind: Literal["label"] = "label"
    object_id: LogicalId
    layer: BindingName
    name: BindingName
    at: Point


class Device(VariableModel):
    kind: Literal["device"] = "device"
    object_id: LogicalId
    variant: LogicalId
    at: Point


class Via(VariableModel):
    kind: Literal["via"] = "via"
    object_id: LogicalId
    variant: LogicalId
    at: Point


Object = Annotated[Rect | Path | Device | Via | Label, Field(discriminator="kind")]


class Layout(VariableModel):
    objects: Annotated[tuple[Object, ...], Field(max_length=512)] = ()

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if len({o.object_id for o in self.objects}) != len(self.objects):
            raise ValueError("owned_duplicate_id")
        object.__setattr__(self, "objects", tuple(sorted(self.objects, key=lambda o: o.object_id)))
        return self


def segments(item: Rect | Path) -> tuple[Box, ...]:
    """Decompose a flush-ended Manhattan path, including square outside corners."""
    if isinstance(item, Rect):
        return (item.box,)
    r = item.width // 2
    result: list[Box] = []
    for i, (x, y) in enumerate(item.points[:-1]):
        u, v = item.points[i + 1]
        if x == u:
            result.append((x - r, min(y, v), x + r, max(y, v)))
        else:
            result.append((min(x, u), y - r, max(x, u), y + r))
        if i:
            result.append((x - r, y - r, x + r, y + r))
    return tuple(result)


def _translate(box: Box, delta: Point) -> Box:
    x, y = delta
    return _BOX.validate_python((x + box[0], y + box[1], x + box[2], y + box[3]), strict=True)


def bounds(item: Object, catalog: Catalog) -> Box:
    if isinstance(item, Label):
        return (*item.at, *item.at)
    if isinstance(item, (Via, Device)):
        spec = catalog.via(item.variant) if isinstance(item, Via) else catalog.device(item.variant)
        return _translate(spec.box, item.at)
    parts = segments(item)
    return _BOX.validate_python(
        (
            min(b[0] for b in parts),
            min(b[1] for b in parts),
            max(b[2] for b in parts),
            max(b[3] for b in parts),
        ),
        strict=True,
    )


def validate_layout(layout: Layout, catalog: Catalog) -> None:
    instances: set[str] = set()
    pins: set[str] = set()
    metal: dict[str, list[Box]] = {}
    for obj in layout.objects:
        x1, y1, x2, y2 = bounds(obj, catalog)
        if any(c % catalog.grid for c in (x1, y1, x2, y2)):
            raise ValueError("owned_off_grid")
        if isinstance(obj, (Rect, Path)):
            width = obj.width if isinstance(obj, Path) else min(x2 - x1, y2 - y1)
            if width < catalog.layer(obj.layer).minimum_width:
                raise ValueError("owned_min_width")
            if isinstance(obj, Path) and (
                width % (2 * catalog.grid) or any(c % catalog.grid for pt in obj.points for c in pt)
            ):
                raise ValueError("owned_off_grid")
            metal.setdefault(obj.layer, []).extend(segments(obj))
        elif isinstance(obj, Device):
            instance = catalog.device(obj.variant).instance
            if instance in instances:
                raise ValueError("owned_duplicate_device")
            instances.add(instance)
    for obj in layout.objects:
        if isinstance(obj, Label):
            x, y = obj.at
            if (
                not catalog.layer(obj.layer).label_purpose
                or obj.name not in catalog.pins
                or obj.name in pins
                or not any(a <= x <= c and b <= y <= d for a, b, c, d in metal.get(obj.layer, ()))
            ):
                raise ValueError("owned_unbound_pin_label")
            pins.add(obj.name)


class Add(VariableModel):
    kind: Literal["add"] = "add"
    item: Object


class Move(VariableModel):
    kind: Literal["move"] = "move"
    object_id: LogicalId
    delta: Point


class Resize(VariableModel):
    kind: Literal["resize"] = "resize"
    object_id: LogicalId
    box: Box | None = None
    width: PositiveDBU | None = None
    points: Points | None = None
    variant: LogicalId | None = None

    @model_validator(mode="after")
    def one_form(self) -> Self:
        if (
            sum(
                (
                    self.box is not None,
                    self.width is not None or self.points is not None,
                    self.variant is not None,
                )
            )
            != 1
        ):
            raise ValueError("owned_resize_shape")
        return self


class Delete(VariableModel):
    kind: Literal["delete"] = "delete"
    object_id: LogicalId


Edit = Annotated[Add | Move | Resize | Delete, Field(discriminator="kind")]
_BATCH: TypeAdapter[tuple[Edit, ...]] = TypeAdapter(
    Annotated[tuple[Edit, ...], Field(min_length=1, max_length=64)]
)


def _move(item: Object, delta: Point) -> Object:
    def shift(point: Point) -> Point:
        return point[0] + delta[0], point[1] + delta[1]

    if isinstance(item, Rect):
        return Rect(object_id=item.object_id, layer=item.layer, box=_translate(item.box, delta))
    if isinstance(item, Path):
        return Path(
            object_id=item.object_id,
            layer=item.layer,
            width=item.width,
            points=tuple(shift(p) for p in item.points),
        )
    return type(item).model_validate({**item.model_dump(), "at": shift(item.at)})


def _resize(item: Object, edit: Resize, catalog: Catalog) -> Object:
    if isinstance(item, Rect) and edit.box:
        return Rect(object_id=item.object_id, layer=item.layer, box=edit.box)
    if isinstance(item, Path) and (edit.width or edit.points):
        return Path(
            object_id=item.object_id,
            layer=item.layer,
            width=edit.width or item.width,
            points=edit.points or item.points,
        )
    if isinstance(item, Via) and edit.variant:
        old, new = catalog.via(item.variant), catalog.via(edit.variant)
        if (old.lower, old.upper) == (new.lower, new.upper):
            return Via(object_id=item.object_id, at=item.at, variant=edit.variant)
    if (
        isinstance(item, Device)
        and edit.variant
        and catalog.device(item.variant).instance == catalog.device(edit.variant).instance
    ):
        return Device(object_id=item.object_id, at=item.at, variant=edit.variant)
    raise ValueError("owned_resize_target")


def apply_edits(
    before: Layout, edits: tuple[Edit, ...], catalog: Catalog, *, repair: bool
) -> Layout:
    """Plan one atomic batch. Repair freezes each schematic binding and physical variant."""
    validate_layout(before, catalog)
    objects = {o.object_id: o for o in before.objects}
    used = set(objects)
    for edit in _BATCH.validate_python(edits, strict=True):
        if isinstance(edit, Add):
            if edit.item.object_id in used:
                raise ValueError("owned_duplicate_id")
            if repair and isinstance(edit.item, Device):
                raise ValueError("owned_device_locked")
            objects[edit.item.object_id] = edit.item
            used.add(edit.item.object_id)
            continue
        item = objects.get(edit.object_id)
        if item is None:
            raise ValueError("owned_unknown_id")
        if isinstance(edit, Move):
            objects[item.object_id] = _move(item, edit.delta)
        elif repair and isinstance(item, Device):
            raise ValueError("owned_device_locked")
        elif isinstance(edit, Delete):
            del objects[item.object_id]
        else:
            objects[item.object_id] = _resize(item, edit, catalog)
    after = Layout(objects=tuple(objects.values()))
    validate_layout(after, catalog)
    if before == after:
        raise ValueError("owned_empty_change")
    return after
