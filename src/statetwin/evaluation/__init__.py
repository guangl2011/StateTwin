"""Scoring, evidence levels and registry."""

from statetwin.evaluation.metrics import (
    AcceptanceTargets,
    InvalidMetricsError,
    MetricsError,
    MetricTarget,
    UnknownPackError,
    load_acceptance_targets,
    parse_acceptance_targets,
)

__all__ = [
    "AcceptanceTargets",
    "InvalidMetricsError",
    "MetricTarget",
    "MetricsError",
    "UnknownPackError",
    "load_acceptance_targets",
    "parse_acceptance_targets",
]

# I04-9: scoring, aggregation, reports and the evidence gate. The harness
# (statetwin.evaluation.harness) additionally pulls in sandbox and engine
# modules; the command imports it on demand instead of at package import.
from statetwin.evaluation.aggregate import (  # noqa: E402
    RUN_LEVEL_METRICS,
    VARIABLE_METRICS,
    AggregateScore,
    MetricStats,
    aggregate_runs,
)
from statetwin.evaluation.evidence import (  # noqa: E402
    LEVEL_CLAIMS,
    LEVEL_DATA_TYPES,
    EvidenceDecision,
    claim_for_data_type,
    request_evidence_raise,
)
from statetwin.evaluation.report import (  # noqa: E402
    MetricResult,
    build_report,
    evaluate_metrics,
    render_markdown,
    report_status,
    write_reports,
)
from statetwin.evaluation.runs import (  # noqa: E402
    RunObservations,
    RunScore,
    SamplePair,
    VariableRunScore,
    score_run,
)
from statetwin.evaluation.value import (  # noqa: E402
    CaseValue,
    ValueComparison,
    three_case_value,
)

__all__ += [
    "RUN_LEVEL_METRICS",
    "VARIABLE_METRICS",
    "AggregateScore",
    "CaseValue",
    "EvidenceDecision",
    "LEVEL_CLAIMS",
    "LEVEL_DATA_TYPES",
    "MetricResult",
    "MetricStats",
    "RunObservations",
    "RunScore",
    "SamplePair",
    "ValueComparison",
    "VariableRunScore",
    "aggregate_runs",
    "build_report",
    "claim_for_data_type",
    "evaluate_metrics",
    "render_markdown",
    "report_status",
    "request_evidence_raise",
    "score_run",
    "three_case_value",
    "write_reports",
]
