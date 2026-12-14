"""Error model (section 7.2): RFC 9457 problem+json with the platform error codes.

Domain and application code raise AppError subclasses. Messages are safe to show to users; technical detail
goes to logs only.
"""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    status: int = 500
    code: str = "INTERNAL_ERROR"
    title: str = "Something went wrong"

    def __init__(
        self,
        detail: str | None = None,
        *,
        errors: list[dict[str, str]] | None = None,
        extra: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail or self.title)
        self.detail = detail or self.title
        self.errors = errors or []
        self.extra = extra or {}
        self.headers = headers or {}

    def problem(self, instance: str, request_id: str | None) -> dict[str, Any]:
        body: dict[str, Any] = {
            "type": f"https://errors.smarttvet.example/concierge/{self.code.lower().replace('_', '-')}",
            "title": self.title,
            "status": self.status,
            "code": self.code,
            "detail": self.detail,
            "instance": instance,
            "request_id": request_id,
        }
        if self.errors:
            body["errors"] = self.errors
        body.update(self.extra)
        return body


class ValidationFailed(AppError):
    status, code, title = 422, "VALIDATION_FAILED", "Validation failed"


class Unauthenticated(AppError):
    status, code, title = 401, "UNAUTHENTICATED", "Please sign in"


class Forbidden(AppError):
    status, code, title = 403, "FORBIDDEN", "You do not have access to this"


class NotFound(AppError):
    status, code, title = 404, "NOT_FOUND", "We could not find that record"


class Conflict(AppError):
    status, code, title = 409, "CONFLICT", "This action conflicts with the current state"


class StateConflict(Conflict):
    """A state machine transition that is not allowed (section 4.6)."""

    code, title = "STATE_CONFLICT", "That change is not allowed in the current state"


class PreconditionFailed(AppError):
    status, code, title = 412, "PRECONDITION_FAILED", "This record changed. Review it and try again"


class IdempotencyConflict(AppError):
    status, code, title = 409, "IDEMPOTENCY_CONFLICT", "This request key was already used with different data"


class RateLimited(AppError):
    status, code, title = 429, "RATE_LIMITED", "Too many requests. Please wait and try again"


class UpstreamUnavailable(AppError):
    status, code, title = 503, "UPSTREAM_UNAVAILABLE", "A College system is not available right now"


class IdentityNotLinked(AppError):
    status, code, title = 403, "IDENTITY_NOT_LINKED", "This number is not linked to a student yet"


class OtpInvalid(AppError):
    status, code, title = 422, "OTP_INVALID", "We could not sign you in with these details"


class OtpRateLimited(AppError):
    status, code, title = 429, "OTP_RATE_LIMITED", "Too many attempts. Please try again later"


class ChannelOptOut(AppError):
    status, code, title = 409, "CHANNEL_OPT_OUT", "This student has not opted in to this channel"


class ArticleNotApproved(AppError):
    status, code, title = 409, "ARTICLE_NOT_APPROVED", "The article is not ready for this step"


class SlotUnavailable(AppError):
    status, code, title = 409, "SLOT_UNAVAILABLE", "The slot is no longer available"


class TicketLocked(AppError):
    status, code, title = 409, "TICKET_LOCKED", "Another agent is working on this ticket"


class WindowClosed(AppError):
    """FR-CC-CV-08: free text outside the WhatsApp 24-hour window must use an approved template."""

    status, code, title = 409, "TEMPLATE_REQUIRED", "The 24-hour WhatsApp window has closed. Choose an approved template"


def field_error(field: str, code: str, message: str) -> dict[str, str]:
    return {"field": field, "code": code, "message": message}
