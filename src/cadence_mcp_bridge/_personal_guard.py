"""Private-VM guest fragment, also loaded by a pinned Python 2.6 site.

Only the operator may supply the copy/creation primitives. No process launch,
file selection or permission changes are exposed through these helpers.
"""

import os
import sys

if sys.version_info[0] >= 3:  # noqa: UP036 - also sent to Python 2.6
    from typing import Any  # noqa: F401 - guest-compatible type comments


def personal_space(dedicated, volume_decrease, byte_limit, headroom):
    # type: (int, int, int, int) -> bool
    values = (dedicated, volume_decrease, byte_limit, headroom)
    if any(type(v).__name__ not in ("int", "long") for v in values):
        return False
    if dedicated < 0 or headroom <= 0 or byte_limit <= 0:
        return False
    return max(dedicated, volume_decrease, 0) + headroom < byte_limit


def personal_backup(
    copying, source, tree_hash, backups, cname, map_data, mkdir_private, put, checked_backup
):
    # type: (Any, str, str, str, str, Any, Any, Any, Any) -> tuple[object, str]
    """Fail before creating a layout if any closed backup step is uncertain."""
    names = [cname] + [v[0] for v in map_data]
    if (
        os.path.lexists(backups)
        or len(names) < 2
        or len(set(names)) != len(names)
        or any(not s or s in (".", "..") or "/" in s or "\\" in s for s in names)
    ):
        raise ValueError("backup_destination")
    mkdir_private(backups)
    result = copying.copy_owned(source, os.path.join(backups, cname), tree_hash)
    for leaf, raw, expected in map_data:
        put(os.path.join(backups, leaf), raw, expected)
    observed = checked_backup()
    if not observed or len(observed) != 64:
        raise ValueError("backup_unconfirmed")
    return result, observed
