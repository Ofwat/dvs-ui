"""Stable application API for starting and polling basic validation jobs."""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil
from typing import Protocol

from application.basic_validation_models import (
    BasicValidationPoll,
    BasicValidationRequest,
)


class BasicValidationJobs(Protocol):
    """Job transport port implemented by local workers or a future durable queue."""

    def validate_request(self, request: BasicValidationRequest) -> None: ...

    def submit(self, owner_id: str, request: BasicValidationRequest) -> str: ...

    def replace(self, owner_id: str, request: BasicValidationRequest) -> str: ...

    def poll(self, owner_id: str, job_id: str) -> BasicValidationPoll: ...

    def cancel(self, owner_id: str, job_id: str) -> bool: ...


@dataclass(frozen=True)
class BasicValidationApplication:
    """Use cases for the basic validation flow, independent of Dash and transport."""

    jobs: BasicValidationJobs

    def start(self, owner_id: str, request: BasicValidationRequest) -> str:
        self.jobs.validate_request(request)
        return self.jobs.replace(owner_id, request)

    def poll(self, owner_id: str, job_id: str) -> BasicValidationPoll:
        return self.jobs.poll(owner_id, job_id)

    def cancel(self, owner_id: str, job_id: str) -> bool:
        return self.jobs.cancel(owner_id, job_id)

    def shutdown(self) -> None:
        """Close the backing adapter when the desktop application exits."""
        shutdown = getattr(self.jobs, "shutdown", None)
        if callable(shutdown):
            shutdown()


def estimate_validation_seconds(request: BasicValidationRequest) -> int:
    """Return a rough size-based estimate for display, never for job control."""
    encoded_size = 0
    for contents in (request.candidate_contents, request.template_contents):
        if not isinstance(contents, str):
            continue
        payload = contents.partition(",")[2]
        if not payload:
            continue
        padding = len(payload) - len(payload.rstrip("="))
        encoded_size += max(0, (len(payload) * 3 // 4) - padding)
    # Recent local benchmarks take roughly 10 seconds per MB for the larger
    # examples. Keep this visibly approximate; workbook structure also matters.
    return min(1_800, max(5, ceil(encoded_size / 100_000)))
