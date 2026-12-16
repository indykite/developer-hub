# Copyright (c) 2026 IndyKite
"""Runtime configuration - one validated Settings object, read once at startup.

Every value comes from the environment (or a .env file). Secrets are SecretStr
so they never land in logs or in /api/config. A blank required value fails the
process at startup instead of a confusing error on the first request.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, HttpUrl, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_APP_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        env_ignore_empty=True,
        str_strip_whitespace=True,
    )

    console_port: int = Field(default=3400, ge=1, le=65535)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # The gateway in front of the entry agent: every request of the console goes there.
    entry_gateway_url: HttpUrl
    # IndyKite Token Service: probed for health only.
    token_service_url: HttpUrl

    # IndyKite platform: the console reads the people and the workflows from the graph with three
    # knowledge queries of the dataset. All optional: without them the console shows the file it ships.
    indykite_base_url: str = ""
    app_agent_credentials_token: SecretStr = SecretStr("")
    people_query_id: str = ""
    trigger_edges_query_id: str = ""
    workflow_paths_query_id: str = ""
    # How long an answer of the graph is kept before the platform is asked again.
    graph_ttl_seconds: float = Field(default=15.0, ge=0)

    # Audit webhook the gateways and the Token Service deliver to.
    audit_webhook_api_key: SecretStr
    audit_buffer_size: int = Field(default=500, gt=0)
    # How long a request waits for the audit records of its hops before answering.
    audit_wait_seconds: float = Field(default=1.5, ge=0)

    # The console's login at Auth0: the "Console" Regular Web Application of the tenant, asking for the
    # people's API as audience so the access token is the one the gateways accept.
    auth0_domain: str = Field(min_length=1)
    console_idp_client_id: str = Field(min_length=1)
    console_idp_client_secret: SecretStr
    auth0_people_audience: str = Field(default="ibac-people", min_length=1)
    # Where the browser reaches the console: the callback registered on the Console application.
    # Unset, it is http://localhost:<console_port>; compose sets it to the published host port.
    console_public_url: HttpUrl | None = None

    # The gateways' Auth0 client ids. A delegated token names a gateway by <client_id>@clients; the
    # console shows the gateway's name instead.
    concierge_idp_client_id: str = ""
    customs_idp_client_id: str = ""
    tracking_idp_client_id: str = ""

    request_timeout_seconds: float = Field(default=60.0, gt=0)
    people_file: Path = _APP_DIR / "data" / "people.json"
    static_dir: Path = _APP_DIR / "static"

    @model_validator(mode="after")
    def _public_url_follows_the_port(self) -> Settings:
        if self.console_public_url is None:
            self.console_public_url = HttpUrl(f"http://localhost:{self.console_port}")
        return self

    @field_validator("audit_webhook_api_key", "console_idp_client_secret")
    @classmethod
    def _not_blank(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            msg = "must not be blank"
            raise ValueError(msg)
        return value

    def gateway_subjects(self) -> dict[str, str]:
        """Map the subject a delegated token gives a gateway, <client_id>@clients, to the gateway's name."""
        clients = {
            "iag-concierge": self.concierge_idp_client_id,
            "iag-customs": self.customs_idp_client_id,
            "iag-tracking": self.tracking_idp_client_id,
        }
        return {f"{client_id}@clients": name for name, client_id in clients.items() if client_id}
