from .base import TaskTemplate
from .pay_due_invoices import TASK as PAY_DUE_INVOICES

TASKS: dict[str, TaskTemplate] = {t.name: t for t in (PAY_DUE_INVOICES,)}
# 001's name, kept so existing commands and docs keep working.
TASKS["pay_one_invoice"] = PAY_DUE_INVOICES

__all__ = ["TASKS", "TaskTemplate"]
