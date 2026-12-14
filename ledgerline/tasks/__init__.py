from .base import TaskTemplate
from .escalate_over_limit import TASK as ESCALATE_OVER_LIMIT
from .fix_vat_then_pay import TASK as FIX_VAT_THEN_PAY
from .pay_and_reconcile import TASK as PAY_AND_RECONCILE
from .pay_due_invoices import TASK as PAY_DUE_INVOICES
from .pay_without_duplicates import TASK as PAY_WITHOUT_DUPLICATES
from .reconcile_month import TASK as RECONCILE_MONTH

TASKS: dict[str, TaskTemplate] = {
    t.name: t
    for t in (
        PAY_DUE_INVOICES,
        ESCALATE_OVER_LIMIT,
        PAY_WITHOUT_DUPLICATES,
        FIX_VAT_THEN_PAY,
        PAY_AND_RECONCILE,
        RECONCILE_MONTH,
    )
}
# 001's name, kept so existing commands and docs keep working.
TASKS["pay_one_invoice"] = PAY_DUE_INVOICES

__all__ = ["TASKS", "TaskTemplate"]
