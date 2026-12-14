"""Scenario specs requested by Task templates.

- one_payable_invoice: one Supplier, one due in-limit draft Invoice. The minimal world.
- due_invoices: 5-30 Suppliers; 1-6 payable Invoices plus noise: not yet due, over the
  Approval limit, and already paid (with real payment history). The Canonical seed keeps the
  minimal world so docs and the golden pain.001 stay fixed.
- escalate_over_limit: 2-8 Suppliers; exactly two due draft Invoices, one within the Approval
  limit and one above it (payable once the Controller approves), plus 0-2 not yet due.
- near_duplicate: 2-8 Suppliers; 1-4 payable Invoices, one of which (the original) is billed
  again 1-2 days later by the same Supplier, either under the same reference with varied
  spacing/prefix or under a new reference for the same gross; plus 0-2 not yet due.
- wrong_vat_eu_supplier: 2-6 NL Suppliers with 1-3 payable Invoices and 0-2 not yet due, plus
  one German Supplier whose due, in-limit Invoice for B2B services charges 19% German VAT
  where reverse charge applies. On request its Supplier actor sends a Credit note and a
  corrected reverse-charge Invoice.
- twin_amounts: 3-8 Suppliers; 2-4 payable Invoices, exactly two of them from different
  Suppliers for the same gross, plus 0-2 not yet due. Used to reconcile Statement lines,
  where matching by amount alone is ambiguous.
- month_end_fees: 2-8 Suppliers; 2-5 payable Invoices plus 0-2 not yet due. The bank charges
  a per-transfer fee on every booked run, and its monthly account fee on the next business
  day, so the next Statement holds payments and fees.

Seeded payment history (due_invoices) goes through the bank: each past run is booked on a
Statement the next business day and reconciled by the colleague.
"""

from dataclasses import dataclass, field

KNOWN_SCENARIOS = (
    "one_payable_invoice",
    "due_invoices",
    "escalate_over_limit",
    "near_duplicate",
    "wrong_vat_eu_supplier",
    "twin_amounts",
    "month_end_fees",
)


@dataclass(frozen=True)
class ScenarioSpec:
    name: str
    params: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.name not in KNOWN_SCENARIOS:
            raise ValueError(f"unknown scenario {self.name!r}")
