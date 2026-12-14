"""Scenario specs requested by Task templates."""

from dataclasses import dataclass, field

KNOWN_SCENARIOS = ("one_payable_invoice",)


@dataclass(frozen=True)
class ScenarioSpec:
    name: str
    params: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.name not in KNOWN_SCENARIOS:
            raise ValueError(f"unknown scenario {self.name!r}")
