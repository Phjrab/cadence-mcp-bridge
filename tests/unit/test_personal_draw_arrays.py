"""Synthetic geometry tests for a registered array."""

from __future__ import annotations

import unittest

from cadence_mcp_bridge.personal_draw_arrays import check_arrays
from cadence_mcp_bridge.personal_registration import Data, Refused

type Pose = tuple[str, list[int]]


def box(x: int, y: int, direction: str = "R0") -> Pose:
    # Odd dimensions with a lower-left reference, on a negative world grid.
    x, y = -31 + 12 * x, -53 + 16 * y
    return direction, [x, y, x + 5, y + 7]


def example() -> tuple[Data, dict[str, Pose]]:
    return {
        "Bank": {
            "rows": 2,
            "columns": 2,
            "pitch": [12, 16],
            "terminals": ["Hi", "Lo"],
            "orientation": "same",
            "unit_value": 3,
            "groups": {
                "A": {"members": ["A1", "A2"], "nets": ["NA", "G"], "total": 6},
                "B": {"members": ["B1", "B2"], "nets": ["NB", "G"], "total": 6},
            },
            "border": None,
        }
    }, {"A1": box(0, 0), "A2": box(1, 1), "B1": box(1, 0), "B2": box(0, 1)}


def border(
    arrays: Data, poses: dict[str, Pose], negative: str = "MY", positive: str = "MY"
) -> None:
    ring: list[str] = []
    for x in range(-1, 3):
        for y in range(-1, 3):
            if 0 <= x < 2 and 0 <= y < 2:
                continue
            name = f"D{len(ring)}"
            ring.append(name)
            poses[name] = box(x, y, negative if (x, y) < (1 - x, 1 - y) else positive)
    arrays["Bank"]["border"] = {"members": ring, "nets": ["G", "G"]}


class ArrayTest(unittest.TestCase):
    def test_odd_width_and_negative_world_centre(self) -> None:
        arrays, poses = example()
        poses["Unrelated"] = box(99, 99)
        self.assertEqual(
            check_arrays(arrays, poses),
            {
                "Bank": {
                    "active_units": 4,
                    "border_units": 0,
                    "opposite_pairs": 2,
                    "center2_dbu": [-45, -83],
                    "groups": {
                        "A": {"count": 2, "registered_total": 6, "center2_dbu": [-45, -83]},
                        "B": {"count": 2, "registered_total": 6, "center2_dbu": [-45, -83]},
                    },
                    "max_centroid_error_dbu": 0,
                },
            },
        )
        self.assertEqual(check_arrays({}, poses), {})

    def test_spatial_opposite_must_be_same_group(self) -> None:
        arrays, poses = example()
        poses["A2"], poses["B1"] = poses["B1"], poses["A2"]
        with self.assertRaisesRegex(Refused, "^draw_array_opposite_group$"):
            check_arrays(arrays, poses)

    def test_equal_centroids_do_not_replace_point_pairs(self) -> None:
        arrays, _ = example()
        rule = arrays["Bank"]
        rule.update(
            rows=4,
            columns=4,
            groups={
                "A": {"members": [f"A{i}" for i in range(4)], "nets": ["NA", "G"], "total": 12},
                "B": {"members": [f"B{i}" for i in range(12)], "nets": ["NB", "G"], "total": 36},
            },
        )
        a_sites = ((0, 0), (0, 3), (3, 1), (3, 2))
        b_sites = [(x, y) for x in range(4) for y in range(4) if (x, y) not in a_sites]
        poses = {
            f"{group}{i}": box(x, y)
            for group, sites in (("A", a_sites), ("B", b_sites))
            for i, (x, y) in enumerate(sites)
        }
        self.assertEqual(tuple(map(sum, zip(*a_sites, strict=True))), (6, 6))
        with self.assertRaisesRegex(Refused, "^draw_array_opposite_group$"):
            check_arrays(arrays, poses)

    def test_same_direction_is_array_wide_not_just_pairs(self) -> None:
        arrays, poses = example()
        poses["B1"], poses["B2"] = box(1, 0, "MX"), box(0, 1, "MX")
        with self.assertRaisesRegex(Refused, "^draw_array_orientation$"):
            check_arrays(arrays, poses)

    def test_opposite_direction_pairs_include_reflections(self) -> None:
        arrays, poses = example()
        arrays["Bank"]["orientation"] = "opposite"
        poses.update(A2=box(1, 1, "R180"), B1=box(1, 0, "MX"), B2=box(0, 1, "MY"))
        border(arrays, poses, "MX", "MY")
        self.assertEqual(check_arrays(arrays, poses)["Bank"]["opposite_pairs"], 8)
        poses["A2"] = box(1, 1, "MX")
        with self.assertRaisesRegex(Refused, "^draw_array_orientation$"):
            check_arrays(arrays, poses)

    def test_complete_border_has_own_same_direction(self) -> None:
        arrays, poses = example()
        border(arrays, poses)
        result = check_arrays(arrays, poses)["Bank"]
        self.assertEqual(
            (result["active_units"], result["border_units"], result["opposite_pairs"]), (4, 12, 8)
        )
        poses["D0"] = box(-1, -1, "R0")
        with self.assertRaisesRegex(Refused, "^draw_array_orientation$"):
            check_arrays(arrays, poses)

    def test_missing_border_slot_and_wrong_ring_location(self) -> None:
        arrays, poses = example()
        border(arrays, poses)
        arrays["Bank"]["border"]["members"].remove("D0")
        with self.assertRaisesRegex(Refused, "^draw_array_border$"):
            check_arrays(arrays, poses)
        arrays["Bank"]["border"]["members"].append("D0")
        poses["D0"] = box(-2, -1, "MY")
        with self.assertRaisesRegex(Refused, "^draw_array_border$"):
            check_arrays(arrays, poses)

    def test_odd_by_odd_only_same_supports_central_unit(self) -> None:
        arrays, poses = example()
        rule = arrays["Bank"]
        rule.update(
            rows=3,
            columns=3,
            groups={
                "A": {"members": [f"A{i}" for i in range(9)], "nets": ["NA", "G"], "total": 27},
            },
        )
        poses = {f"A{i}": box(i % 3, i // 3) for i in range(9)}
        self.assertEqual(check_arrays(arrays, poses)["Bank"]["opposite_pairs"], 4)
        rule["orientation"] = "opposite"
        with self.assertRaisesRegex(Refused, "^draw_array_orientation$"):
            check_arrays(arrays, poses)

    def test_off_pitch_and_duplicate_world_centre(self) -> None:
        arrays, poses = example()
        poses["A1"][1][0] += 1  # Shift only the actual doubled centre.
        with self.assertRaisesRegex(Refused, "^draw_array_grid$"):
            check_arrays(arrays, poses)
        poses["A1"] = poses["A2"]
        with self.assertRaisesRegex(Refused, "^draw_array_duplicate_site$"):
            check_arrays(arrays, poses)

    def test_border_counts_toward_cap(self) -> None:
        arrays, poses = example()
        rule = arrays["Bank"]
        rule.update(rows=16, columns=16, border={"members": [], "nets": ["G", "G"]})
        with self.assertRaisesRegex(Refused, "^draw_array_size$"):
            check_arrays(arrays, poses)
        rule["border"] = None
        rule["groups"] = {
            "A": {"members": [f"A{i}" for i in range(256)], "nets": ["NA", "G"], "total": 768},
        }
        poses = {f"A{i}": box(i % 16, i // 16) for i in range(256)}
        self.assertEqual(check_arrays(arrays, poses)["Bank"]["active_units"], 256)

    def test_strict_geometry_input_and_missing_pose(self) -> None:
        arrays, poses = example()
        arrays["Bank"]["pitch"] = [True, 16]
        with self.assertRaisesRegex(Refused, "^draw_array_grid$"):
            check_arrays(arrays, poses)
        arrays["Bank"]["pitch"] = [12, 16]
        poses["A1"][1][0] = True
        with self.assertRaisesRegex(Refused, "^draw_array_box$"):
            check_arrays(arrays, poses)
        del poses["A1"]
        with self.assertRaisesRegex(Refused, "^draw_array_pose_missing$"):
            check_arrays(arrays, poses)
        del arrays["Bank"]["border"]
        with self.assertRaisesRegex(Refused, "^draw_array_border$"):
            check_arrays(arrays, poses)


if __name__ == "__main__":
    unittest.main()
