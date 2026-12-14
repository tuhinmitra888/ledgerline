"""Result type returned by every Verifier."""

from typing import Literal

from pydantic import BaseModel


class Check(BaseModel):
    name: str
    passed: bool
    detail: str = ""


class Result(BaseModel):
    reward: Literal[0, 1]
    checks: list[Check]
    invariant_violations: list[Check]
