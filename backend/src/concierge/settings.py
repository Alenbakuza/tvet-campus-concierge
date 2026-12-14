"""Process configuration (twelve-factor, section 5.1 "Configuration").

Infrastructure settings come from environment variables prefixed CONCIERGE_. Business parameters that the
College changes (thresholds, SLAs, quiet hours) are NOT here: they live in core.settings and are read through
concierge.shared.params so that they change without a deployment (section 8.6).
"""

from __future__ import annotations

import base64
import hashlib
from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Deterministic development keys. They are only accepted when env == "local" or "test"; any other environment
# refuses to start without real keys (see _require_real_keys_outside_local).
_DEV_SEED = b"campus-concierge-local-development-only"


def _dev_key(label: str) -> str:
    return base64.b64encode(hashlib.sha256(_DEV_SEED + label.encode()).digest()).decode()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CONCIERGE_", env_file=".env", extra="ignore")

    env: Literal["local", "test", "dev", "staging", "production"] = "local"
    app_name: str = "concierge"
    public_base_url: str = "http://localhost:8000"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173", "http://localhost:5174"])

    database_url: str = "postgresql+psycopg://postgres@localhost:5432/concierge"
    db_pool_size: int = 10
    db_statement_timeout_ms: int = 10_000
    redis_url: str | None = None  # None: in-memory store (single process only, local/test)
    amqp_url: str | None = None  # None: in-process event bus and job runner

    # Jobs: "inline" runs background work in the API process (local and tests); "celery" uses workers.
    job_mode: Literal["inline", "celery"] = "inline"
    run_scheduler_in_process: bool = False

    # Identity (section 10.2). With oidc_issuer unset, tokens are issued and verified locally (dev only).
    oidc_issuer: str | None = None
    oidc_audience: str = "concierge-api"
    oidc_jwks_url: str | None = None
    local_jwt_private_key_pem: str | None = None  # generated at start-up in local/test when absent
    access_token_ttl_seconds: int = 600
    student_refresh_ttl_days: int = 30
    dev_login_enabled: bool = True  # /dev/login for seeded staff; forced off outside local/test

    # Authorisation: "local" evaluates the policy matrix in-process; "cerbos" calls a Cerbos PDP.
    authz_mode: Literal["local", "cerbos"] = "local"
    cerbos_url: str = "http://localhost:3592"

    # Cryptography (section 6.1, 10.3). Base64 32-byte keys. Production values come from Vault / KMS.
    data_key_b64: str = Field(default_factory=lambda: _dev_key("data"))
    blind_index_key_b64: str = Field(default_factory=lambda: _dev_key("blind-index"))
    audit_hmac_key_b64: str = Field(default_factory=lambda: _dev_key("audit"))
    otp_pepper_b64: str = Field(default_factory=lambda: _dev_key("otp"))

    # Channel providers (section 7.4). Secrets come from Vault in production.
    whatsapp_app_secret: str = "local-whatsapp-app-secret"  # noqa: S105 - local only; refused elsewhere
    whatsapp_verify_token: str = "local-verify-token"  # noqa: S105 - local only; refused elsewhere
    sms_webhook_secret: str = "local-sms-secret"  # noqa: S105 - local only; refused elsewhere
    messaging_provider: Literal["fake", "hub"] = "fake"
    integration_hub_url: str = "http://integration-hub:8080"

    # Core services (section 4.2). "fake" uses in-repo simulators backed by the core stand-in schema.
    student_record_provider: Literal["fake", "core"] = "fake"
    ai_gateway_provider: Literal["fake", "gateway"] = "fake"
    ai_gateway_url: str = "http://ai-gateway:8080"
    object_store_path: str = "./var/objects"
    malware_scanner: Literal["fake", "clamav"] = "fake"
    clamav_host: str = "localhost"
    clamav_port: int = 3310

    upload_max_bytes: int = 25 * 1024 * 1024
    verification_base_url: str = "http://localhost:5174/verify"  # student app public page

    @model_validator(mode="after")
    def _require_real_keys_outside_local(self) -> Settings:
        if self.env in ("local", "test"):
            return self
        self.dev_login_enabled = False
        dev_labels = {
            "data_key_b64": "data",
            "blind_index_key_b64": "blind-index",
            "audit_hmac_key_b64": "audit",
            "otp_pepper_b64": "otp",
        }
        for name, label in dev_labels.items():
            if getattr(self, name) == _dev_key(label):
                raise ValueError(f"{name} must be set from the secret store outside local and test")
        if any(v.startswith("local-") for v in (self.whatsapp_app_secret, self.whatsapp_verify_token, self.sms_webhook_secret)):
            raise ValueError("provider webhook secrets must be set outside local and test")
        if not self.oidc_issuer:
            raise ValueError("oidc_issuer (Keycloak realm) must be set outside local and test")
        return self

    @property
    def is_local(self) -> bool:
        return self.env in ("local", "test")


@lru_cache
def get_settings() -> Settings:
    return Settings()
