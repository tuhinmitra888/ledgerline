from .base import TaskTemplate
from .escalate_over_limit import TASK as ESCALATE_OVER_LIMIT
from .pay_due_invoices import TASK as PAY_DUE_INVOICES
from .pay_without_duplicates import TASK as PAY_WITHOUT_DUPLICATES

TASKS: dict[str, TaskTemplate] = {
    t.name: t for t in (PAY_DUE_INVOICES, ESCALATE_OVER_LIMIT, PAY_WITHOUT_DUPLICATES)
}
# 001's name, kept so existing commands and docs keep working.
TASKS["pay_one_invoice"] = PAY_DUE_INVOICES

__all__ = ["TASKS", "TaskTemplate"]
