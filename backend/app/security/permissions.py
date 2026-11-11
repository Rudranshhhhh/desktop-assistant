from enum import StrEnum


class PermissionLevel(StrEnum):
    SAFE = "safe"
    MODERATE = "moderate"
    SENSITIVE = "sensitive"


class PermissionDecision(StrEnum):
    ALLOWED = "allowed"
    CONFIRMATION_REQUIRED = "confirmation_required"


class PermissionManager:
    def check(
        self,
        level: PermissionLevel,
        *,
        confirmed: bool = False,
    ) -> PermissionDecision:
        if level in (PermissionLevel.MODERATE, PermissionLevel.SENSITIVE) and not confirmed:
            return PermissionDecision.CONFIRMATION_REQUIRED
        return PermissionDecision.ALLOWED
