"""Deterministic host-only electrical response fixture for exercising the whole control loop."""

from __future__ import annotations

from hashlib import sha256

from cadence_mcp_bridge.prelayout_campaign import Mode, StageRequest, StageResult
from cadence_mcp_bridge.prelayout_search import SearchDefinition, SearchObservation, candidate_id
from cadence_mcp_bridge.variable_contracts import canonical_digest


class PlanningBackend:
    mode: Mode = "plan_only"
    binding_sha256 = sha256(b"prelayout/no-native-enrollment/v1").hexdigest()

    def available(self, request: StageRequest) -> bool:
        return False

    def submit(self, request: StageRequest) -> StageResult:
        raise ValueError("no enrolled candidate geometry backend")

    def lookup(self, request: StageRequest) -> StageResult:
        raise ValueError("planning backend has no submissions")


class HostFixture:
    """A dimensionless response surface, scaled into the example metric units."""

    mode: Mode = "host_fixture"
    binding_sha256 = sha256(b"prelayout/analytic-control-flow-fixture/v1").hexdigest()

    def __init__(self, definition: SearchDefinition) -> None:
        self.definition = definition

    def available(self, request: StageRequest) -> bool:
        return canonical_digest(self.definition) == request.definition_sha256

    def _values(self, values: dict[str, int]) -> tuple[dict[str, float], dict[str, float]]:
        variables = self.definition.variables
        # Relative position on each declared discrete axis; opposition gives a real tradeoff.
        offsets = [
            (v.levels.index(values[v.name]) - v.levels.index(v.baseline)) / (len(v.levels) - 1)
            for v in variables
        ]
        drive = sum((1 if i % 2 == 0 else -1) * x for i, x in enumerate(offsets))
        energy = sum(x * x for x in offsets)
        scales = {"dB": 40.0, "W": 1e-4, "Hz": 1e6, "V": 0.5, "A": 1e-5}
        op = {v.op_key: float(1 + abs(x)) for v, x in zip(variables, offsets, strict=True)}
        metrics: dict[str, float] = {}
        for i, metric in enumerate(self.definition.metrics):
            value = scales.get(metric.unit, 1.0) * (
                1.0 + ((-1) ** i * drive - energy / 3) / (len(variables) + 1)
            )
            (op if metric.phase == "op" else metrics)[metric.name] = value
        return metrics, op

    def seed(self) -> SearchObservation:
        d = self.definition
        metrics, op = self._values(d.baseline)
        return SearchObservation(
            candidate_id=candidate_id(d, d.baseline),
            round_index=0,
            values=d.baseline,
            conditions_sha256=d.conditions_sha256,
            metrics=metrics,
            op=op,
            status="COMPLETE",
            artifact_sha256=self.binding_sha256,
        )

    def submit(self, request: StageRequest) -> StageResult:
        return self.lookup(request)

    def lookup(self, request: StageRequest) -> StageResult:
        if not self.available(request):
            raise ValueError("fixture request changed")
        raw, op = self._values(request.candidate.values)
        phase = "dc" if request.phase == "dc_op" else "ac"
        metrics = {
            m.name: raw[m.name]
            for m in self.definition.metrics
            if m.phase == phase and request.phase != "geometry"
        }
        digest = canonical_digest(request)
        return StageResult(
            operation_id=request.operation_id,
            request_sha256=digest,
            status="SUCCEEDED",
            artifact_sha256=sha256((self.binding_sha256 + digest).encode()).hexdigest(),
            metrics=metrics,
            op=op if request.phase == "dc_op" else {},
        )
