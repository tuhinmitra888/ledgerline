"""Domain errors. Messages are shown to agents: factual, never hinting at planted facts."""


class DomainError(Exception):
    """Base class for every error a domain action can raise."""


class NotFound(DomainError):
    pass


class ValidationFailed(DomainError):
    pass


class InvalidState(DomainError):
    pass


class PermissionDenied(DomainError):
    pass
