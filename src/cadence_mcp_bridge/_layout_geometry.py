"""Fixed geometry projection for the registered Python 2.6 layout worker.

This file is a hash-pinned, optional asset. The worker supplies its verified
renderer. It has no launcher, transport, persistence or user script interface.
"""

# mypy: disable-error-code="no-untyped-def,no-untyped-call"
# ruff: noqa: UP031
import copy
from decimal import Decimal, localcontext


def one(items, field, key):
    rows = [row for row in items if row[field] == key]
    if len(rows) != 1:
        raise ValueError("layout_geometry_registration_required")
    return rows[0]


def check_registration(registration):
    catalog = registration["geometry_catalog"]
    scope = registration.get("rule_scope")
    libraries = registration["libraries"]
    lib = one(libraries, "name", catalog["schematic_library"])
    path = lib["path"] + "/" + catalog["schematic_cell"] + "/schematic"
    protected = one(registration["protected_views"], "path", path)
    if (
        not scope
        or scope["rule_pack_sha256"] != catalog["rule_pack_sha256"]
        or protected["tree_sha256"] != catalog["schematic_tree_sha256"]
        or any(
            registration.get(k) is not None
            for k in (
                "orientation_qualification",
                "instance_terminal_qualification",
                "instance_terminal_observation_scope",
                "seed",
            )
        )
        or any(
            route["binding"][field] != catalog[field]
            for route in registration["routes"]
            for field in ("workspace_id", "design_id", "source_baseline_sha256")
        )
    ):
        raise ValueError("layout_geometry_scope_mismatch")
    for row in catalog["placements"]:
        one(libraries, "name", row["master"]["library"])


def dbu(render, value, tech):
    render.token(value, r"^-?[0-9]{1,32}(\.[0-9]{1,46})?$")
    with localcontext() as context:
        context.prec = 128
        scaled = Decimal(value) * tech["dbu_per_um"]
        if scaled != scaled.to_integral_value() or scaled % tech["manufacturing_grid_dbu"]:
            raise ValueError("layout_geometry_grid")
        return render.integer(int(scaled))


def position(render, pair, tech):
    if not isinstance(pair, list) or len(pair) != 2:
        raise ValueError("layout_geometry_point")
    return {"x": dbu(render, pair[0], tech), "y": dbu(render, pair[1], tech)}


def bounds(render, points, grid):
    box = {
        "lower_left": {"x": min(x for x, y in points), "y": min(y for x, y in points)},
        "upper_right": {"x": max(x for x, y in points), "y": max(y for x, y in points)},
    }
    render.grid_bbox(box, grid)
    return box


def placed_box(render, box, origin, orientation, tech):
    if orientation not in tech["supported_orientations"]:
        raise ValueError("layout_geometry_orientation")
    a, b, c, d = render.ORIENTATION_MATRICES[orientation]
    corners = []
    for x in (box["lower_left"]["x"], box["upper_right"]["x"]):
        for y in (box["lower_left"]["y"], box["upper_right"]["y"]):
            corners.append((origin["x"] + a * x + b * y, origin["y"] + c * x + d * y))
    return bounds(render, corners, tech["manufacturing_grid_dbu"])


def path_box(render, points, width, tech):
    grid = tech["manufacturing_grid_dbu"]
    if not 2 <= len(points) <= 64 or width <= 0 or width % (2 * grid):
        raise ValueError("layout_path_bounds")
    previous = None
    corners = []
    for index, point in enumerate(points):
        render.grid_point(point, grid)
        if index == 0:
            continue
        other = points[index - 1]
        horizontal = point["y"] == other["y"]
        if horizontal == (point["x"] == other["x"]) or horizontal == previous:
            raise ValueError("layout_path_turn")
        previous = horizontal
        for end in (point, other):
            for delta in (-width // 2, width // 2):
                corners.append(
                    (
                        end["x"] if horizontal else end["x"] + delta,
                        end["y"] + delta if horizontal else end["y"],
                    )
                )
    return bounds(render, corners, grid)


def check_device(render, row, instance, tech):
    if (
        instance["master_id"] != row["master"]["master_id"]
        or instance["parameters"] != row["effective_cdf"]
        or instance["pcell_submaster"] is not True
        or instance["bbox_dbu"]
        != placed_box(
            render, row["bbox_dbu"], instance["origin_dbu"], instance["orientation"], tech
        )
    ):
        raise ValueError("layout_schematic_cdf_or_bbox_mismatch")


def check_via(render, row, via, tech):
    if (
        row["lower"] not in tech["allowed_layer_purposes"]
        or row["upper"] not in tech["allowed_layer_purposes"]
        or via["bbox_dbu"] != placed_box(render, row["bbox_dbu"], via["origin_dbu"], "R0", tech)
    ):
        raise ValueError("layout_via_mismatch")


def normalize(render, catalog, edit, tech):
    key = render.token(edit["object_id"], render.LOGICAL)
    kind = edit["kind"]
    if kind == "add_path":
        if set(edit) != set(("object_id", "kind", "layer", "purpose", "points_um", "width_um")):
            raise ValueError("layout_path_fields")
        pair = {"layer": render.token(edit["layer"]), "purpose": render.token(edit["purpose"])}
        minima = [
            rule["minimum_dbu"]
            for rule in catalog["widths"]
            if rule["layer"] == pair["layer"] and rule["purpose"] == pair["purpose"]
        ]
        width = dbu(render, edit["width_um"], tech)
        if pair not in tech["allowed_layer_purposes"] or len(minima) != 1 or width < minima[0]:
            raise ValueError("layout_path_width_not_permitted")
        points = [position(render, point, tech) for point in edit["points_um"]]
        shape = dict(
            pair,
            object_id=key,
            kind="path",
            width_dbu=width,
            points_dbu=points,
            bbox_dbu=path_box(render, points, width, tech),
        )
        return {"kind": kind, "shape": shape}
    origin = position(render, edit["origin_um"], tech)
    if kind == "add_via":
        if set(edit) != set(("object_id", "kind", "via_id", "origin_um")):
            raise ValueError("layout_via_fields")
        row = one(catalog["vias"], "via_id", edit["via_id"])
        via = {
            "object_id": key,
            "via_id": row["via_id"],
            "origin_dbu": origin,
            "bbox_dbu": placed_box(render, row["bbox_dbu"], origin, "R0", tech),
        }
        check_via(render, row, via, tech)
        return {"kind": kind, "via": via}
    if kind != "place_instance" or set(edit) != set(
        (
            "object_id",
            "kind",
            "origin_um",
            "schematic_instance_id",
            "master_id",
            "parameters",
            "orientation",
        )
    ):
        raise ValueError("layout_placement_fields")
    row = one(catalog["placements"], "schematic_instance_id", edit["schematic_instance_id"])
    obj = {
        "object_id": key,
        "master_id": edit["master_id"],
        "orientation": edit["orientation"],
        "origin_dbu": origin,
        "pcell_submaster": True,
        "parameters": edit["parameters"],
        "schematic_instance_id": row["schematic_instance_id"],
        "bbox_dbu": placed_box(render, row["bbox_dbu"], origin, edit["orientation"], tech),
    }
    check_device(render, row, obj, tech)
    return {"kind": kind, "instance": obj}


def predict(render, catalog, before, plan, digest):
    binding = before["binding"]
    request = plan["request"]
    expected = copy.deepcopy(before)
    extra = expected["geometry"]
    if (
        plan["schema_version"] != 2
        or request["binding"] != binding
        or not binding["parent_revision_id"]
        or any(
            binding[k] != catalog[k]
            for k in ("design_id", "workspace_id", "source_baseline_sha256")
        )
        or request["expected_baseline_sha256"] != before["semantic_sha256"]
        or plan["catalog_sha256"] != digest(catalog)
        or extra["catalog_sha256"] != plan["catalog_sha256"]
        or plan["rule_pack_sha256"] != catalog["rule_pack_sha256"]
        or extra["rule_pack_sha256"] != plan["rule_pack_sha256"]
        or not 1 <= len(request["edits"]) <= 64
    ):
        raise ValueError("layout_geometry_scope_mismatch")
    existing = before["instances"] + before["pins"] + before["shapes"]
    seen = set(obj["object_id"] for obj in existing + extra["placements"] + extra["vias"])
    placed = set(obj["schematic_instance_id"] for obj in extra["placements"])
    commands = []
    for edit in request["edits"]:
        if edit["object_id"] in seen:
            raise ValueError("layout_duplicate_object_id")
        seen.add(edit["object_id"])
        command = normalize(render, catalog, edit, before["technology"])
        commands.append(command)
        if command["kind"] == "place_instance":
            source = command["instance"]["schematic_instance_id"]
            if source in placed:
                raise ValueError("layout_schematic_instance_already_placed")
            placed.add(source)
            extra["placements"].append(command["instance"])
        elif command["kind"] == "add_via":
            extra["vias"].append(command["via"])
        else:
            expected["shapes"].append(command["shape"])
    if digest(commands) != digest(plan["normalized_edits"]):
        raise ValueError("layout_geometry_command_mismatch")
    if len(expected["shapes"]) > 4096 or len(extra["vias"]) > 1024:
        raise ValueError("layout_geometry_object_limit")
    for group in ("placements", "vias"):
        extra[group].sort(key=lambda obj: obj["object_id"])
    return expected


def numeric(render, parameter):
    value = render.token(parameter["value"], r"^-?[0-9]{1,32}(\.[0-9]{1,46})?$")
    kind = parameter["value_type"]
    if kind == "int" and "." not in value:
        render.integer(int(value))
    elif kind == "float":
        if "." not in value:
            value += ".0"
    else:
        raise ValueError("layout_geometry_numeric_type")
    return "list(%s %s %s)" % (render.quote(parameter["name"]), render.quote(kind), value)


def parameters(render, row):
    return "list(%s)" % " ".join(numeric(render, p) for p in row["effective_cdf"])


def placement_table(render, catalog):
    return "list(%s)" % " ".join(
        "list(%s %s %s %s)"
        % (
            render.quote(row["schematic_name"]),
            render.quote(row["master"]["library"]),
            render.quote(row["master"]["cell"]),
            parameters(render, row),
        )
        for row in catalog["placements"]
    )


def edits_script(render, catalog, tech, commands):
    lines = []
    scale = tech["dbu_per_um"]
    if not 1 <= len(commands) <= 64:
        raise ValueError("layout_geometry_command_limit")
    for command in commands:
        kind = command["kind"]
        if kind == "place_instance":
            obj = command["instance"]
            row = one(catalog["placements"], "schematic_instance_id", obj["schematic_instance_id"])
            render.grid_point(obj["origin_dbu"], tech["manufacturing_grid_dbu"])
            check_device(render, row, obj, tech)
            lines.extend(
                [
                    'master=dbOpenCellViewByType(%s %s "layout" "maskLayout" "r")'
                    % (render.quote(row["master"]["library"]), render.quote(row["master"]["cell"])),
                    'unless(master && master~>isParamCell mcpLayoutFail("geometry_not_pcell"))',
                    "created=dbCreateParamInst(cv master %s %s %s 1 %s)"
                    % (
                        render.quote(row["schematic_name"]),
                        render.point(obj["origin_dbu"], scale),
                        render.quote(obj["orientation"]),
                        parameters(render, row),
                    ),
                    'unless(dbClose(master) mcpLayoutFail("geometry_master_close"))',
                ]
            )
        elif kind == "add_via":
            obj = command["via"]
            row = one(catalog["vias"], "via_id", obj["via_id"])
            render.grid_point(obj["origin_dbu"], tech["manufacturing_grid_dbu"])
            check_via(render, row, obj, tech)
            lines.extend(
                [
                    "viaDef=techFindViaDefByName(techGetTechFile(cv) %s)"
                    % render.quote(row["definition"]),
                    'unless(viaDef mcpLayoutFail("geometry_via_definition_missing"))',
                    'created=dbCreateVia(cv viaDef %s "R0" nil)'
                    % render.point(obj["origin_dbu"], scale),
                ]
            )
        elif kind == "add_path":
            obj = command["shape"]
            pair = {"layer": obj["layer"], "purpose": obj["purpose"]}
            minima = [
                rule["minimum_dbu"]
                for rule in catalog["widths"]
                if (rule["layer"], rule["purpose"]) == (obj["layer"], obj["purpose"])
            ]
            width = render.integer(obj["width_dbu"])
            if (
                obj["kind"] != "path"
                or pair not in tech["allowed_layer_purposes"]
                or len(minima) != 1
                or width < minima[0]
                or path_box(render, obj["points_dbu"], width, tech) != obj["bbox_dbu"]
            ):
                raise ValueError("layout_geometry_path_mismatch")
            lines.append(
                'created=dbCreatePath(cv list(%s %s) list(%s) %s "truncate")'
                % (
                    render.quote(obj["layer"]),
                    render.quote(obj["purpose"]),
                    " ".join(render.point(p, scale) for p in obj["points_dbu"]),
                    render.coordinate(width, scale),
                )
            )
        else:
            raise ValueError("layout_geometry_unknown_command")
        lines.extend(
            [
                'unless(created mcpLayoutFail("geometry_create_failed"))',
                'unless(dbReplaceProp(created "mcpLayoutObjectId" "string" %s) '
                'mcpLayoutFail("geometry_tag_failed"))' % render.quote(obj["object_id"], True),
            ]
        )
    return "\n".join(lines)


def view_script(render, catalog, route, source=None, selectors=None, tech=None, commands=None):
    """Three fixed forms only. All master identities originate in the sealed catalog."""
    target = render.binding(route["cellview"])
    policy = route["layer_policy"]
    render.layer_policy(policy)
    lines = [
        render.PRELUDE + render.GEOMETRY_PRELUDE,
        "devices=%s" % placement_table(render, catalog),
        "mcpV2Source(%s %s devices)"
        % (render.quote(catalog["schematic_library"]), render.quote(catalog["schematic_cell"])),
    ]
    mutate = source is not None or commands is not None
    if source is not None:
        parent = render.binding(source)
        if parent == target or commands is not None:
            raise ValueError("layout_distinct_copy_only")
        lines.extend(
            [
                'when(ddGetObj(%s) mcpLayoutFail("destination_already_exists"))' % target,
                'src=dbOpenCellViewByType(%s "maskLayout" "r")' % parent,
                'unless(src mcpLayoutFail("source_open_failed"))',
                render.layer_policy_call(policy, "src"),
                "cv=dbCopyCellView(src %s nil nil nil)" % target,
                'unless(cv && dbClose(src) mcpLayoutFail("geometry_copy_failed"))',
            ]
        )
    elif commands is not None:
        lines.extend(
            [
                'cv=dbOpenCellViewByType(%s "maskLayout" "a")' % target,
                'unless(cv mcpLayoutFail("working_revision_open_failed"))',
            ]
        )
    if mutate:
        if not route["owned"] or route["read_only"] or not route["binding"]["parent_revision_id"]:
            raise ValueError("layout_owned_working_revision_required")
        lines.extend(
            [
                render.layer_policy_call(policy),
                render.tags_script(selectors, tech["dbu_per_um"]),
            ]
        )
        if commands is not None:
            lines.append(edits_script(render, catalog, tech, commands))
        lines.extend(
            [
                'unless(dbSave(cv) mcpLayoutFail("save_failed"))',
                'unless(dbClose(cv) mcpLayoutFail("close_failed"))',
            ]
        )
    lines.extend(
        [
            'cv=dbOpenCellViewByType(%s "maskLayout" "r")' % target,
            'unless(cv mcpLayoutFail("reopen_failed"))',
            render.layer_policy_call(policy, collect=True)[:-1] + " t)",
            "mcpV2Collect(cv devices)",
            'unless(dbClose(cv) mcpLayoutFail("close_failed"))',
        ]
    )
    if mutate:
        lines.append('printf("MCP_LAYOUT_SAVED_REOPENED|1\\n")')
    lines.append("exit()\n")
    return "\n".join(lines).encode("ascii")


def parse_rows(render, catalog, snapshot, rows, digest):
    """Require the second frame and compare observed physical values to the catalog."""
    tech = snapshot["technology"]
    placements, vias, parameters = [], [], {}
    seen = set(o["object_id"] for g in ("instances", "shapes", "pins") for o in snapshot[g])
    if any(inst["pcell_submaster"] for inst in snapshot["instances"]):
        raise ValueError("layout_geometry_unqualified_pcell")

    def point(fields):
        return {"x": render.integer(int(fields[0])), "y": render.integer(int(fields[1]))}

    def box(fields):
        return {"lower_left": point(fields[:2]), "upper_right": point(fields[2:])}

    for fields in rows:
        if len(fields) < 2:
            raise ValueError("layout_geometry_malformed_frame")
        key = render.token(fields[1], render.LOGICAL)
        kind = fields[0]
        if kind == "A" and len(fields) == 5:
            name = render.token(fields[2])
            if (key, name) in parameters:
                raise ValueError("layout_duplicate_parameter")
            value = render.token(
                fields[4], r"^-?[0-9]{1,32}(\.[0-9]{1,46})?([eE][+-]?[0-9]{1,3})?$"
            )
            parameters[(key, name)] = (fields[3], Decimal(value))
            continue
        if key in seen:
            raise ValueError("layout_duplicate_object_id")
        seen.add(key)
        if kind == "J" and len(fields) == 12:
            row = one(catalog["placements"], "schematic_name", fields[2])
            master = row["master"]
            if [master["library"], master["cell"]] != fields[3:5]:
                raise ValueError("layout_pcell_master_mismatch")
            obj = {
                "object_id": key,
                "schematic_instance_id": row["schematic_instance_id"],
                "master_id": master["master_id"],
                "parameters": row["effective_cdf"],
                "orientation": fields[5],
                "origin_dbu": point(fields[6:8]),
                "pcell_submaster": True,
                "bbox_dbu": box(fields[8:]),
            }
            render.grid_point(obj["origin_dbu"], tech["manufacturing_grid_dbu"])
            check_device(render, row, obj, tech)
            placements.append(obj)
        elif kind == "V" and len(fields) == 10 and fields[3] == "R0":
            row = one(catalog["vias"], "definition", fields[2])
            obj = {
                "object_id": key,
                "via_id": row["via_id"],
                "origin_dbu": point(fields[4:6]),
                "bbox_dbu": box(fields[6:]),
            }
            render.grid_point(obj["origin_dbu"], tech["manufacturing_grid_dbu"])
            check_via(render, row, obj, tech)
            vias.append(obj)
        elif kind == "W" and 13 <= len(fields) <= 137 and len(fields) % 2 == 1:
            pair = {"layer": fields[2], "purpose": fields[3]}
            width = render.integer(int(fields[4]))
            points = [point(fields[i : i + 2]) for i in range(9, len(fields), 2)]
            observed = box(fields[5:9])
            if pair not in tech["allowed_layer_purposes"] or observed != path_box(
                render, points, width, tech
            ):
                raise ValueError("layout_path_readback_mismatch")
            snapshot["shapes"].append(
                dict(
                    pair,
                    object_id=key,
                    kind="path",
                    width_dbu=width,
                    points_dbu=points,
                    bbox_dbu=observed,
                )
            )
        else:
            raise ValueError("layout_geometry_malformed_frame")
    if (
        len(snapshot["shapes"]) > 4096
        or len(vias) > 1024
        or len(set(row["schematic_instance_id"] for row in placements)) != len(placements)
    ):
        raise ValueError("layout_geometry_inventory")
    for obj in placements:
        for spec in obj["parameters"]:
            if parameters.pop((obj["object_id"], spec["name"]), None) != (
                spec["value_type"],
                Decimal(spec["value"]),
            ):
                raise ValueError("layout_pcell_readback_mismatch")
    if parameters:
        raise ValueError("layout_unexpected_parameters")
    snapshot["geometry"] = {
        "schema_version": 2,
        "catalog_sha256": digest(catalog),
        "rule_pack_sha256": catalog["rule_pack_sha256"],
        "placements": sorted(placements, key=lambda obj: obj["object_id"]),
        "vias": sorted(vias, key=lambda obj: obj["object_id"]),
    }
