"""Write evidence belongs to a single invocation, including its child tasks."""

from dataclasses import dataclass, field
from threading import Lock

from app.core import request_context
from .errors import ExecutionState


@dataclass(slots=True)
class WriteEvidence:
    state: ExecutionState = ExecutionState.NOT_SENT
    frozen: bool = False
    cancelled_before_dispatch: bool = False
    lock: Lock = field(default_factory=Lock)

    def record(self, state: ExecutionState):
        with self.lock:
            if self.frozen or self.state in (ExecutionState.COMPLETED, ExecutionState.REJECTED):
                raise RuntimeError("write outcome is final")
            if self.state is state:
                raise RuntimeError("duplicate dispatch")
            self.state = state

    def finish(self):
        with self.lock:
            self.frozen = True
            return self.state


def active_write() -> WriteEvidence:
    evidence = request_context.write_evidence.get()
    if evidence is None:
        raise RuntimeError("no active write")
    return evidence


def record_write_dispatch() -> None:
    active_write().record(ExecutionState.UNKNOWN)


def record_write_outcome(state: ExecutionState) -> None:
    if state is not ExecutionState.COMPLETED and state is not ExecutionState.REJECTED:
        raise ValueError("expected confirmed write outcome")
    active_write().record(state)
