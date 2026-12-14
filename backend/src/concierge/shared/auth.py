"""Authentication (section 7.1, 10.2).

Production: Keycloak issues OAuth 2.1 access tokens (JWT, 10 minutes). The API validates signature, issuer,
audience, expiry and azp against a cached JWKS. Student PWA sign-in is a custom Keycloak authenticator that uses
the same OTP challenge as WhatsApp linking.

Local and test: `LocalTokenService` signs RS256 tokens with a key generated at start-up and publishes its JWKS at
/.well-known/jwks.json, so the verification path is the same code as production (only the key source differs).
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from concierge.shared import clock
from concierge.shared.errors import Unauthenticated
from concierge.shared.ids import new_id

PrincipalKind = Literal["student", "staff", "system", "anonymous"]

STAFF_ROLES = frozenset(
    {
        "agent",
        "supervisor",
        "knowledge_manager",
        "content_editor",
        "communications_officer",
        "appointment_officer",
        "document_officer",
        "administrator",
        "information_officer",
        "analyst",
    }
)


@dataclass(frozen=True)
class Principal:
    id: uuid.UUID
    kind: PrincipalKind
    roles: frozenset[str] = frozenset()
    campus_ids: frozenset[uuid.UUID] = frozenset()
    all_campuses: bool = False
    queue_ids: frozenset[uuid.UUID] = frozenset()
    mfa: bool = False
    name: str | None = None
    session_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict, compare=False, hash=False)

    @property
    def is_staff(self) -> bool:
        return self.kind == "staff"

    @property
    def is_student(self) -> bool:
        return self.kind == "student"

    def has(self, *roles: str) -> bool:
        return bool(self.roles.intersection(roles))

    @property
    def primary_role(self) -> str:
        order = [
            "administrator",
            "information_officer",
            "supervisor",
            "knowledge_manager",
            "agent",
            "communications_officer",
            "document_officer",
            "appointment_officer",
            "content_editor",
            "analyst",
            "student",
        ]
        for r in order:
            if r in self.roles:
                return r
        return self.kind


SYSTEM_PRINCIPAL = Principal(id=uuid.UUID(int=0), kind="system", roles=frozenset({"system"}))


class LocalTokenService:
    """Issues and verifies RS256 tokens. Used for local/test, and for student PWA sessions until the Keycloak
    custom authenticator is configured (integration point documented in docs/integration-points.md)."""

    def __init__(self, issuer: str, audience: str, private_key_pem: str | None = None, access_ttl: int = 600) -> None:
        if private_key_pem:
            self._key = serialization.load_pem_private_key(private_key_pem.encode(), password=None)
        else:
            self._key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.issuer, self.audience, self.access_ttl = issuer, audience, access_ttl
        self.kid = "local-" + uuid.uuid5(uuid.NAMESPACE_URL, issuer).hex[:8]
        self._public = self._key.public_key()  # type: ignore[union-attr]

    def jwks(self) -> dict[str, Any]:
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self._public))
        jwk.update({"kid": self.kid, "use": "sig", "alg": "RS256"})
        return {"keys": [jwk]}

    def issue(
        self,
        p: Principal,
        ttl: int | None = None,
        token_type: str = "access",  # noqa: S107 - token kind, not a secret
        extra: dict[str, Any] | None = None,
    ) -> str:
        now = int(clock.now().timestamp())
        claims: dict[str, Any] = {
            "iss": self.issuer,
            "aud": self.audience,
            "sub": str(p.id),
            "iat": now,
            "exp": now + (ttl or self.access_ttl),
            "jti": str(new_id()),
            "typ": token_type,
            "kind": p.kind,
            "roles": sorted(p.roles),
            "campus_ids": sorted(str(c) for c in p.campus_ids),
            "all_campuses": p.all_campuses,
            "amr": ["mfa", "otp"] if p.mfa else ["otp"],
            "name": p.name,
            "sid": p.session_id,
            "azp": "concierge-web",
        }
        if extra:
            claims.update(extra)
        return jwt.encode(claims, self._key, algorithm="RS256", headers={"kid": self.kid})  # type: ignore[arg-type]

    def decode(self, token: str, expected_type: str = "access") -> dict[str, Any]:
        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                self._public,
                algorithms=["RS256"],
                audience=self.audience,
                issuer=self.issuer,  # type: ignore[arg-type]
                options={"require": ["exp", "iat", "sub", "iss", "aud"]},
                leeway=5,
            )
        except jwt.ExpiredSignatureError as exc:
            raise Unauthenticated("Your session has expired") from exc
        except jwt.PyJWTError as exc:
            raise Unauthenticated() from exc
        if claims.get("typ", "access") != expected_type:
            raise Unauthenticated()
        return claims


class OidcVerifier:
    """Verifies Keycloak tokens against the realm JWKS (cached by PyJWKClient)."""

    def __init__(self, issuer: str, audience: str, jwks_url: str | None = None) -> None:
        self.issuer, self.audience = issuer, audience
        self._jwks = jwt.PyJWKClient(jwks_url or f"{issuer}/protocol/openid-connect/certs", cache_keys=True)

    def decode(self, token: str) -> dict[str, Any]:
        try:
            key = self._jwks.get_signing_key_from_jwt(token)
            claims: dict[str, Any] = jwt.decode(
                token, key.key, algorithms=["RS256", "ES256"], audience=self.audience, issuer=self.issuer, leeway=5
            )
        except jwt.PyJWTError as exc:
            raise Unauthenticated() from exc
        if claims.get("azp") not in {"concierge-web", "concierge-service-desk", "concierge-student", None}:
            raise Unauthenticated()
        # Map Keycloak's realm_access.roles to the flat claim used by the policy engine.
        if "roles" not in claims:
            claims["roles"] = claims.get("realm_access", {}).get("roles", [])
            claims["kind"] = "student" if "student" in claims["roles"] else "staff"
        return claims


def principal_from_claims(claims: dict[str, Any]) -> Principal:
    roles = frozenset(r for r in claims.get("roles", []) if r in STAFF_ROLES | {"student"})
    kind: PrincipalKind = "student" if claims.get("kind") == "student" else "staff"
    if kind == "staff" and not roles.intersection(STAFF_ROLES):
        raise Unauthenticated()
    return Principal(
        id=uuid.UUID(claims["sub"]),
        kind=kind,
        roles=roles if kind == "staff" else frozenset({"student"}),
        campus_ids=frozenset(uuid.UUID(c) for c in claims.get("campus_ids", [])),
        all_campuses=bool(claims.get("all_campuses")),
        mfa="mfa" in (claims.get("amr") or []),
        name=claims.get("name"),
        session_id=claims.get("sid"),
    )
