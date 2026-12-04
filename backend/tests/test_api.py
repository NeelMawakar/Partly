from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from partly.models import Unit
from partly.pipeline.commute import compute_commutes
from partly.pipeline.dedupe import upsert_listing
from partly.scrapers.base import RawLandlord, RawListing


def raw(**kw):
    base = dict(source="osu_offcampus", source_id="1", url="https://x/1", title="27 East Patterson Avenue",
                street="27 East Patterson Avenue", rent=1900, rent_per_person=475, beds=3, baths=1,
                lat=40.009884, lng=-83.00935, is_available=True, available_date=date(2027, 8, 1),
                landlord=RawLandlord(name="S&G Properties", phone="614-395-1993"))
    base.update(kw)
    return RawListing(**base)


@pytest.fixture
def client(db):
    upsert_listing(db, raw())
    # far away (~8 km), cheaper, 1 bed
    upsert_listing(db, raw(source="krg", source_id="k1", url="https://k/1", title="Far Place", street="9 Far Rd",
                           rent=900, rent_per_person=None, beds=1, lat=40.07, lng=-83.05,
                           available_date=date(2027, 6, 1), landlord=RawLandlord(name="Kohr Royer Griffith")))
    # leased
    upsert_listing(db, raw(source="pella", source_id="p1", url="https://p/1", title="Leased", street="5 Leased Ave",
                           rent=1500, rent_per_person=None, beds=2, is_available=False, lat=40.0, lng=-83.0))
    # per-person only (5 beds x $500)
    upsert_listing(db, raw(source_id="2", title="Rooms", street="399 E 13th Ave", rent=None, rent_per_person=500,
                           beds=5, lat=40.0, lng=-83.001))
    db.commit()
    upsert_listing(db, raw(rent=1850))  # price drop on the first one
    db.commit()
    compute_commutes(db, db.exec(select(Unit)).all())
    from partly.api.main import create_app
    with TestClient(create_app()) as c:  # fresh app: its own rate-limit counters
        yield c


def test_list_defaults_hide_unavailable(client):
    body = client.get("/api/listings").json()
    titles = [r["title"] for r in body["results"]]
    assert body["total"] == 3 and "Leased" not in titles
    assert titles[0] == "Far Place"  # sorted by effective rent ascending
    assert client.get("/api/listings", params={"include_unavailable": True}).json()["total"] == 4


def test_filters(client):
    get = lambda **p: [r["title"] for r in client.get("/api/listings", params=p).json()["results"]]
    assert get(max_rent=1000) == ["Far Place"]
    assert set(get(max_rent_pp=600)) == {"27 East Patterson Avenue", "Rooms"}  # per-person 475 and 500
    assert get(beds_min=4) == ["Rooms"]
    assert "Far Place" not in get(max_commute=30, mode="walk")
    assert "Far Place" in get(max_commute=45, mode="drive")
    assert get(available_by="2027-07-01") == ["Far Place"]
    assert get(source="krg") == ["Far Place"]
    assert get(q="patterson") == ["27 East Patterson Avenue"]


def test_effective_rent_for_per_person_listing(client):
    rooms = next(r for r in client.get("/api/listings").json()["results"] if r["title"] == "Rooms")
    assert rooms["rent"] is None and rooms["rent_per_person"] == 500 and rooms["effective_rent"] == 2500


def test_serialized_shape(client):
    r = next(r for r in client.get("/api/listings").json()["results"] if r["title"] == "27 East Patterson Avenue")
    assert r["rent"] == 1850 and r["landlord"]["phone"] == "614-395-1993"
    assert set(r["commute"]) == {"walk", "bike", "drive"} and r["commute_method"] == "estimate"
    assert r["source_label"] == "OSU Off-Campus" and r["days_listed"] == 0


def test_detail_includes_price_history(client):
    item = next(r for r in client.get("/api/listings").json()["results"] if r["title"] == "27 East Patterson Avenue")
    d = client.get(f"/api/listings/{item['id']}").json()
    assert [p["rent"] for p in d["price_history"]["osu_offcampus"]] == [1900, 1850]
    assert client.get("/api/listings/99999").status_code == 404


def test_meta(client):
    m = client.get("/api/meta").json()
    assert m["market"]["key"] == "columbus" and m["active_units"] == 4
    assert set(m["sources"]) == {"osu_offcampus", "pella", "krg"}
    assert m["commute_provider"] == "estimate"


def test_meta_reports_redirects(client, db):
    from partly.models import CrawlRun

    db.add(CrawlRun(source="krg", status="ok", seen=12, redirects=12, connection_mode="pinned"))
    db.commit()
    krg = client.get("/api/meta").json()["sources"]["krg"]
    assert krg["redirects"] == 12 and krg["connection_mode"] == "pinned"


def test_frontend_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "<title>Partly</title>" in r.text


def test_api_hides_stored_placeholder_landlord(client, db):
    from partly.models import Landlord

    unit = db.exec(select(Unit)).first()
    stale = Landlord(name="*Landlord Not Listed", name_key="landlord not listed", phone="614-292-0100",
                     email="offcampus@osu.edu")
    db.add(stale)
    db.commit()
    unit.landlord_id = stale.id
    db.add(unit)
    db.commit()
    assert client.get(f"/api/listings/{unit.id}").json()["landlord"] is None


# ---- Input validation, pagination, sorting ------------------------------------------------

def test_missing_listing_is_404(client, db):
    assert client.get("/api/listings/999999").status_code == 404
    orphan = Unit(address_key="1 nowhere|", street="1 Nowhere")  # a unit no source lists any more
    db.add(orphan)
    db.commit()
    assert client.get(f"/api/listings/{orphan.id}").status_code == 404


@pytest.mark.parametrize("params", [
    {"limit": 301}, {"limit": 0}, {"offset": -1}, {"sort": "price"}, {"mode": "train"},
    {"q": "x" * 101}, {"source": "zillow"}, {"available_by": "next week"}, {"beds_min": "two"},
])
def test_invalid_params_are_rejected(client, params):
    assert client.get("/api/listings", params=params).status_code == 422


def test_pagination_sorting_and_search(client):
    get = lambda **p: client.get("/api/listings", params=p).json()
    everything = [r["title"] for r in get()["results"]]
    page = get(limit=1, offset=1)
    assert page["total"] == 3 and [r["title"] for r in page["results"]] == everything[1:2]
    assert get(offset=10)["results"] == []
    walk = [r["commute"]["walk"] for r in get(sort="commute", mode="walk")["results"]]
    assert walk == sorted(walk)
    pp = [r["rent_per_person_est"] for r in get(sort="rent_pp")["results"]]
    assert pp == sorted(pp)
    newest = [r["first_seen"] for r in get(sort="newest")["results"]]
    assert newest == sorted(newest, reverse=True)
    assert [r["title"] for r in get(q="PATTERSON")["results"]] == ["27 East Patterson Avenue"]


# ---- Security headers, CORS, caching, docs, static files ---------------------------------

def _app_client(monkeypatch, **overrides):
    from partly.api.main import create_app
    from partly.config import settings

    for k, v in overrides.items():
        monkeypatch.setattr(settings, k, v)
    return TestClient(create_app())


def test_security_and_cache_headers(client):
    from partly.api.main import API_CACHE

    api, page, missing = client.get("/api/meta"), client.get("/"), client.get("/api/listings/999999")
    for r in (api, page, missing):
        assert "script-src 'self'" in r.headers["content-security-policy"]
        assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"
        assert "strict-transport-security" not in r.headers  # production only
    assert api.headers["cache-control"] == API_CACHE
    assert missing.headers.get("cache-control") != API_CACHE  # errors are never cached by the CDN


def test_production_adds_hsts_and_hides_docs(client, monkeypatch):
    assert client.get("/docs").status_code == 200
    prod = _app_client(monkeypatch, env="production")
    assert prod.get("/docs").status_code == 404 and prod.get("/openapi.json").status_code == 404
    assert prod.get("/api/meta").headers["strict-transport-security"].startswith("max-age=")


def test_cors_only_for_configured_origins(client, monkeypatch):
    origin = {"Origin": "https://evil.test"}
    assert "access-control-allow-origin" not in client.get("/api/meta", headers=origin).headers
    c = _app_client(monkeypatch, cors_origins=("https://partly.test",))
    assert c.get("/api/meta", headers={"Origin": "https://partly.test"}).headers[
        "access-control-allow-origin"] == "https://partly.test"
    assert "access-control-allow-origin" not in c.get("/api/meta", headers=origin).headers


@pytest.mark.parametrize("path", ["/tests/smoke.mjs", "/Tests/smoke.mjs", "/x/../tests/smoke.mjs"])
def test_frontend_test_files_are_not_served(client, path):
    assert client.get(path).status_code == 404
    assert client.get("/app.js").status_code == 200


# ---- Rate limiting -------------------------------------------------------------------------

def test_rate_limit_returns_429_with_retry_after(client, monkeypatch):
    c = _app_client(monkeypatch, rate_limit_per_min=3)
    assert [c.get("/api/meta").status_code for _ in range(3)] == [200] * 3
    r = c.get("/api/meta")
    assert r.status_code == 429 and 1 <= int(r.headers["retry-after"]) <= 60
    assert "cache-control" not in r.headers
    assert c.get("/").status_code == 200  # static files aren't limited
    # Without PARTLY_CLIENT_IP_HEADER (even in production) client headers can't dodge the limit.
    spoof = {"X-Forwarded-For": "1.2.3.4", "X-Real-IP": "5.6.7.8"}
    assert c.get("/api/meta", headers=spoof).status_code == 429
    prod = _app_client(monkeypatch, rate_limit_per_min=1, env="production")
    prod.get("/api/meta")
    assert prod.get("/api/meta", headers=spoof).status_code == 429


def test_rate_limit_keys_on_the_configured_client_ip_header(client, monkeypatch):
    c = _app_client(monkeypatch, rate_limit_per_min=1, client_ip_header="x-real-ip")  # Vercel
    ok = lambda h: c.get("/api/meta", headers=h).status_code
    assert ok({"X-Real-IP": "1.1.1.1"}) == 200
    assert ok({"X-Real-IP": "1.1.1.1"}) == 429
    assert ok({"X-Real-IP": "2.2.2.2"}) == 200


def test_unconfigured_client_ip_headers_are_ignored(client, monkeypatch):
    # Behind a proxy that only appends X-Forwarded-For, a forged X-Real-IP must not buy a bucket.
    c = _app_client(monkeypatch, rate_limit_per_min=1, client_ip_header="x-forwarded-for")
    ok = lambda h: c.get("/api/meta", headers=h).status_code
    assert ok({"X-Forwarded-For": "3.3.3.3"}) == 200
    assert ok({"X-Forwarded-For": "3.3.3.3", "X-Real-IP": "6.6.6.1"}) == 429
    assert ok({"X-Forwarded-For": "9.9.9.9, 3.3.3.3"}) == 429  # forged earlier entry: same client
    assert ok({"X-Forwarded-For": "4.4.4.4"}) == 200


def test_rate_limiter_window_slides():
    from partly.api.limits import RateLimiter, retry_after

    now = [0.0]
    rl = RateLimiter(2, window=60, clock=lambda: now[0])
    assert rl.check("a") == 0 and rl.check("a") == 0
    now[0] = 10
    assert rl.check("a") == pytest.approx(50)  # oldest hit expires at t=60
    assert rl.check("b") == 0
    now[0] = 60
    assert rl.check("a") == 0
    assert retry_after(0.2) == "1" and retry_after(49.1) == "50"


def test_rate_limiter_sweeps_idle_clients_at_most_once_per_window(monkeypatch):
    from partly.api.limits import RateLimiter

    monkeypatch.setattr(RateLimiter, "max_keys", 2)
    now = [0.0]
    rl = RateLimiter(5, window=60, clock=lambda: now[0])

    def hit(t, *keys):
        now[0] = t
        for k in keys:
            rl.check(k)
        return set(rl._hits)

    hit(0, "a")
    assert hit(59, "b", "c") == {"a", "b", "c"}  # over max_keys, but nothing idle yet
    assert hit(61, "d") == {"b", "c", "d"}  # a went idle: swept
    # b and c are idle by t=120, but the last sweep was under a window ago: no rescan yet.
    assert hit(120, "e") == {"b", "c", "d", "e"}
    assert hit(121, "f") == {"e", "f"}
