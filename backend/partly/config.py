"""Runtime configuration. Everything is overridable with environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent


@dataclass(frozen=True)
class Destination:
    key: str
    name: str
    lat: float
    lng: float


@dataclass(frozen=True)
class Market:
    key: str
    name: str
    city: str
    state: str
    destinations: tuple[Destination, ...]
    sources: tuple[str, ...]


COLUMBUS = Market(
    key="columbus",
    name="Ohio State / Columbus",
    city="Columbus",
    state="OH",
    destinations=(
        Destination("osu_union", "Ohio Union, 1739 N High St", 39.99786, -83.00869),
    ),
    sources=("osu_offcampus", "pella", "krg"),
)


@dataclass
class Settings:
    db_url: str = field(
        default_factory=lambda: os.environ.get(
            "PARTLY_DB_URL", f"sqlite:///{BACKEND_DIR / 'data' / 'partly.db'}"
        )
    )
    # Identify ourselves honestly. Set PARTLY_USER_AGENT to add a contact URL/email.
    user_agent: str = field(
        default_factory=lambda: os.environ.get("PARTLY_USER_AGENT", "PartlyBot/0.1")
    )
    # Minimum seconds between requests to the same host (robots.txt Crawl-delay wins if larger).
    min_delay: float = field(default_factory=lambda: float(os.environ.get("PARTLY_MIN_DELAY", "2.0")))
    ors_api_key: str | None = field(default_factory=lambda: os.environ.get("ORS_API_KEY") or None)
    nominatim_url: str = "https://nominatim.openstreetmap.org/search"
    ors_url: str = "https://api.openrouteservice.org/v2/matrix"
    crawl_interval_hours: float = field(
        default_factory=lambda: float(os.environ.get("PARTLY_CRAWL_HOURS", "6"))
    )
    market: Market = COLUMBUS
    # "production" turns on HSTS and hides /docs.
    env: str = field(default_factory=lambda: os.environ.get("PARTLY_ENV", "development"))
    # The one request header holding the real client IP, set (not passed through) by the proxy in
    # front: x-real-ip on Vercel, cf-connecting-ip behind Cloudflare. Unset: the socket peer.
    client_ip_header: str = field(
        default_factory=lambda: os.environ.get("PARTLY_CLIENT_IP_HEADER", "").strip().lower())
    # Origins allowed to call the API cross-site. Empty: same-origin only.
    cors_origins: tuple[str, ...] = field(default_factory=lambda: tuple(
        o.strip() for o in os.environ.get("PARTLY_CORS_ORIGINS", "").split(",") if o.strip()))
    # Requests per minute per client IP on /api/* (per process; also set a Vercel Firewall rule).
    rate_limit_per_min: int = field(default_factory=lambda: int(os.environ.get("PARTLY_RATE_LIMIT_PER_MIN", "120")))
    # Usage budgets per enrich run, so a large backlog can't burn the ORS quota or abuse Nominatim.
    ors_max_requests: int = field(default_factory=lambda: int(os.environ.get("PARTLY_ORS_MAX_REQUESTS", "200")))
    geocode_max_per_run: int = field(
        default_factory=lambda: int(os.environ.get("PARTLY_GEOCODE_MAX_PER_RUN", "300")))

    @property
    def production(self) -> bool:
        return self.env == "production"


settings = Settings()
