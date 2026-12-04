from partly.config import Settings


def test_environment_overrides(monkeypatch):
    monkeypatch.setenv("PARTLY_MIN_DELAY", "3.5")
    monkeypatch.setenv("PARTLY_CORS_ORIGINS", " https://a.test, ,https://b.test ")
    monkeypatch.setenv("PARTLY_ENV", "production")
    monkeypatch.setenv("PARTLY_RATE_LIMIT_PER_MIN", "30")
    monkeypatch.setenv("ORS_API_KEY", "")
    monkeypatch.setenv("PARTLY_TRUST_PROXY", "1")
    s = Settings()
    assert s.min_delay == 3.5 and s.rate_limit_per_min == 30
    assert s.cors_origins == ("https://a.test", "https://b.test")
    assert s.production and s.trust_proxy and s.ors_api_key is None


def test_defaults_are_safe(monkeypatch):
    for var in ("PARTLY_ENV", "PARTLY_CORS_ORIGINS", "PARTLY_TRUST_PROXY"):
        monkeypatch.delenv(var, raising=False)
    s = Settings()
    assert not s.production and not s.trust_proxy and s.cors_origins == ()
    assert s.ors_max_requests > 0 and s.geocode_max_per_run > 0
