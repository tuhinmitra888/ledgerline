"""Scenario specs requested by Task templates.

- one_payable_invoice: one Supplier, one due in-limit draft Invoice. The minimal world.
- due_invoices: 5-30 Suppliers; 1-6 payable Invoices plus noise: not yet due, over the
  Approval limit, and already paid (with real payment history). The Canonical seed keeps the
  minimal world so docs and the golden pain.001 stay fixed.
- escalate_over_limit: 2-8 Suppliers; exactly two due draft Invoices, one within the Approval
  limit and one above it (payable once the Controller approves), plus 0-2 not yet due.
"""

from dataclasses import dataclass, field

KNOWN_SCENARIOS = ("one_payable_invoice", "due_invoices", "escalate_over_limit")


@dataclass(frozen=True)
class ScenarioSpec:
    name: str
    params: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.name not in KNOWN_SCENARIOS:
            raise ValueError(f"unknown scenario {self.name!r}")
