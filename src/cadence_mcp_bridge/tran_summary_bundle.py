"""Explicitly select longer saved-PSF summary support in a successor native package."""

from importlib.resources import files

READER = b"""
_reader_123 = reader
def reader(job_root, analysis, registration, operation_id, plan_sha, input_sha, reader_sha,
           source_operation_id=None):
    if registration.get("schema_version") != 4:
        return _reader_123(job_root, analysis, registration, operation_id, plan_sha, input_sha,
                           reader_sha, source_operation_id)
    if analysis != "tran" or registration["sources"] or registration["transfer"] is not None:
        raise ValueError("summary_tran_only")
    nodes = registration["nodes"]
    for node in nodes:
        logical(node["logical_id"])
        selector(node["selector"])
    root = path(job_root)
    job = root + "/" + operation(operation_id) + "/work"
    source = job if source_operation_id is None else (
        root + "/" + operation(source_operation_id) + "/work")
    header = "|".join(("MCP_GREL_FRAME","4",operation_id,digest(plan_sha),
                       digest(input_sha),digest(reader_sha)))
    return summary_reader(job, source, header, nodes, registration["maximum_samples"],
                          READER_PREAMBLE)
"""

WORKER = b"""
class EdaWorker(EdaWorker):
    def frame(self, data, plan, route, input_sha):
        reader = route["reader"]
        if reader.get("schema_version") != 4:
            return super(EdaWorker, self).frame(data, plan, route, input_sha)
        if plan["analysis"] != "tran":
            raise ValueError("summary_tran_only")
        header = "|".join(("MCP_GREL_FRAME", "4", self.operation_id,
                          self.operations.digest(self.operations.canonical(plan)),input_sha,
                          self.operations.digest(self.operations.canonical(reader))))
        self.rendering.summary_frame(data, header, route["ade"]["inputs"], reader)
"""


def add_summary_assets(assets: dict[str, bytes]) -> None:
    module = files("cadence_mcp_bridge").joinpath("_native_tran_summary.py").read_bytes()
    assets["rendering.py"] += b"\n" + module.replace(b"\r\n", b"\n") + READER
    assets["worker.py"] += WORKER
