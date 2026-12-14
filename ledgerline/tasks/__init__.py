from .base import TaskTemplate
from .pay_one_invoice import TASK as PAY_ONE_INVOICE

TASKS: dict[str, TaskTemplate] = {t.name: t for t in (PAY_ONE_INVOICE,)}

__all__ = ["TASKS", "TaskTemplate"]
