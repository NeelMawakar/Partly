# Partly
An AI-driven real estate agent that automates the apartment hunt for students and graduates by transforming hours of cross-platform searching, transit mapping, and landlord outreach into a simple two-minute intake and an organized calendar of viewings.

## Listing data (Ohio State / Columbus)

The backend in `backend/` scrapes off-campus listings, stores them in SQLite, enriches
them (dedupe, commute times, price history, landlord contact), and serves them to the
frontend at `/api/*`.

### Sources

| Source | What we get | Access notes |
|---|---|---|
| [OSU Off-Campus housing search](https://offcampus.osu.edu/myoffcampus/search-housing.aspx) | ~1,000 listings: rent, beds/baths, move-in date, lease, deposit, amenities, photos, lat/lng, owner contact | robots.txt allows; no anti-automation terms |
| [Pella Company](https://pellaco.com/property-search) | ~110 units incl. leased ones (flagged), lat/lng, photos | robots.txt allows `/property-search`, `/properties/` |
| [Kohr Royer Griffith](https://krgre.com/campus-rentals/) | campus units, amenities, leasing contact | robots.txt allows all |

**Not scraped on purpose:** Buckeye Real Estate, Northsteppe and OSU Properties publish
through AppFolio, whose [listing terms](https://www.appfolio.com/terms/listings) forbid
automated access. Zillow/Apartments.com likewise. Reach those through a data
partnership/feed instead. Before launching commercially, it is worth asking OSU
Off-Campus & Commuter Student Services about a sanctioned feed as well.

The crawler identifies itself (`PartlyBot/0.1`, set `PARTLY_USER_AGENT` to add a contact
URL/email), honours robots.txt and `Crawl-delay`, waits ≥2 s between requests to a
host, and backs off on 429/5xx (honouring `Retry-After`). Redirects are followed by the
crawler itself, not the HTTP client, so every hop is checked against the target's
robots.txt and spaced like any other request. Each crawl records how many redirects it
followed (`redirects` in `/api/meta` and the CLI output); a warning is logged when 10% or
more of a crawl's requests were redirects, which usually means a scraper's URLs have
drifted from the site's canonical ones and should be updated.

**Where the crawler may go.** Every request and redirect hop (including robots.txt
redirects) is refused unless it is `http`/`https`, not an `https` → `http` downgrade, on
one of the scraper's `allowed_hosts` domains, and resolves only to public IP addresses —
never loopback, private, link-local (e.g. cloud metadata `169.254.169.254`) or reserved
ranges. On direct connections the address is also re-checked and pinned at connect time,
so DNS can't swap in an internal address after the check. Behind an HTTP proxy
(`HTTPS_PROXY`), the proxy opens the connections, so only the up-front check applies:
configure the proxy or egress firewall to block private and metadata ranges too. The
up-front check needs local DNS; a host that can't be resolved locally is refused. IPv6
addresses that carry an IPv4 address (IPv4-mapped, NAT64 `64:ff9b::/96`, IPv4-compatible)
are judged by that IPv4 address. A network may instead use its own NAT64 prefix; addresses
under it look like ordinary public IPv6, so no client-side check can recognise them. On such
networks, have the firewall also block private and metadata IPv4 ranges reached through the
NAT64 gateway. Each crawl records which protection applied (`connection_mode`: `pinned`,
`proxied` or `custom`) in `/api/meta`.

### Run it

```bash
cd backend
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt   # Python 3.10+
.venv/bin/pip install -r requirements-dev.txt              # tests, ruff, pip-audit
.venv/bin/python -m partly.cli crawl                      # all sources (~40 min, mostly OSU)
.venv/bin/python -m partly.cli crawl --source krg         # one source
.venv/bin/python -m partly.cli crawl --source osu_offcampus --max-pages 2 --max-details 20   # quick sample
.venv/bin/python -m partly.cli serve                      # API + frontend on http://127.0.0.1:8000
.venv/bin/python -m partly.scheduler                      # re-crawl every 6h (PARTLY_CRAWL_HOURS)
.venv/bin/python -m pytest                                # offline tests against saved pages
```

Opening `frontend/index.html` without the API still works: it falls back to mock data.

### Configuration (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `ORS_API_KEY` | unset | [OpenRouteService](https://openrouteservice.org/dev/#/signup) key (free) for routed walk/bike/drive times. Without it, commutes are straight-line estimates, shown as "(est.)" and recomputed once a key is set. |
| `PARTLY_DB_URL` | `sqlite:///backend/data/partly.db` | SQLAlchemy URL (Postgres works too) |
| `PARTLY_USER_AGENT` | `PartlyBot/0.1` | Crawler identity; add contact info |
| `PARTLY_MIN_DELAY` | `2.0` | Seconds between requests per host |
| `PARTLY_CRAWL_HOURS` | `6` | Scheduler interval |
| `PARTLY_ENV` | `development` | `production` turns on HSTS and hides `/docs` |
| `PARTLY_CLIENT_IP_HEADER` | unset | The one header that holds the real client IP, which your proxy must set, not pass through: `x-real-ip` on Vercel. Rate limits key on it (last entry for `x-forwarded-for`); unset means the socket address |
| `PARTLY_CORS_ORIGINS` | unset | Comma-separated origins allowed to call the API cross-site; unset means same-origin only |
| `PARTLY_RATE_LIMIT_PER_MIN` | `120` | `/api/*` requests per minute per client IP, per process (429 + `Retry-After` beyond it) |
| `PARTLY_ORS_MAX_REQUESTS` | `200` | OpenRouteService calls per enrich run; the rest use estimates and are retried next run |
| `PARTLY_GEOCODE_MAX_PER_RUN` | `300` | Nominatim lookups per enrich run; the rest wait for the next run |

### Production on Vercel

- Set `PARTLY_ENV=production`, `PARTLY_CLIENT_IP_HEADER=x-real-ip` and the other variables in the Vercel project settings, never in the repo.
- If another proxy or CDN sits in front of Vercel (e.g. Cloudflare), `x-real-ip` becomes that proxy's
  address and every user shares a few rate-limit buckets. Point `PARTLY_CLIENT_IP_HEADER` at the header
  the outer proxy sets to the real client IP instead (`cf-connecting-ip` for Cloudflare).
- The in-app rate limit counts per function instance, so it's only a backstop. Add a **Vercel Firewall
  rate-limit rule** for `/api/*` as the real limit.
- `/api/*` responses carry `Cache-Control: s-maxage=300`, so Vercel's edge serves repeat requests without
  invoking the function. Responses must stay non-personal while this header is set.
- SQLite doesn't persist on Vercel: point `PARTLY_DB_URL` at Postgres. The crawler (~40 min) and
  `partly.scheduler` must run outside Vercel (e.g. a GitHub Actions cron or a small worker).
- The `@claude` GitHub workflow is capped at 10 turns and 15 minutes per run. Also set a monthly spend
  limit on its `ANTHROPIC_API_KEY` in the Anthropic Console.

### How the data fits together

- **Unit**: one real place. **SourceListing**: one source's advert for it. Units are matched
  across sources by normalized address + unit label, then by a cross-source fuzzy match
  (≤15 m, same beds, rent within 5%, compatible unit labels).
- **Rent**: `rent` is whole-unit monthly rent; `rent_per_person` is set when a source prices
  per room. The OSU portal's "Total Monthly Rent" range is ambiguous ($475–$1,900 for a
  3-bed is per-person..total; $450–$560 for a 5-bed is per-room), so we only claim a
  whole-unit figure when the numbers make that clear. `effective_rent` in the API fills
  the gap with per-person × beds.
- **Price history**: a `PriceSnapshot` is written on first sight and whenever rent changes.
- **Removals**: after a *complete* crawl of a source, its listings not seen are marked
  inactive (partial/limited runs never deactivate anything).
- **Coordinates** come from the listing pages; Nominatim fills gaps (cached).

### API

- `GET /api/listings`: filters `max_rent`, `max_rent_pp`, `beds_min`, `beds_max`,
  `max_commute` + `mode` (walk|bike|drive), `available_by`, `source`, `q`,
  `include_unavailable`; `sort` = rent|rent_pp|commute|newest; `limit`/`offset`.
- `GET /api/listings/{id}`: one unit with all sources and price history.
- `GET /api/meta`: market, destination, last crawl per source, counts. Each source's last
  crawl includes `redirects` and `connection_mode`; `connection_mode` is `null` for crawls
  recorded before it existed, meaning "unknown", not "unprotected".
