import json
from types import SimpleNamespace

import pytest

from partly import cli


def test_crawl_passes_options_through(monkeypatch, capsys):
    from partly.pipeline import run as runmod

    calls = []

    def fake_crawl(name, **limits):
        calls.append((name, limits))
        return SimpleNamespace(status="ok", seen=2, created=1, price_changes=0, deactivated=0, redirects=0,
                               errors=["e1"])

    monkeypatch.setattr(runmod, "crawl_source", fake_crawl)
    monkeypatch.setattr(runmod, "enrich", lambda: pytest.fail("--no-enrich must skip enrichment"))
    cli.main(["crawl", "--source", "krg", "--max-pages", "1", "--no-enrich"])
    assert calls == [("krg", {"max_pages": 1, "max_details": None})]
    out = capsys.readouterr().out
    assert "krg: status=ok seen=2" in out and "e1" in out


def test_unknown_source_is_rejected():
    with pytest.raises(SystemExit) as e:
        cli.main(["crawl", "--source", "zillow"])
    assert e.value.code == 2


def test_stats_prints_json(db, capsys):
    cli.main(["stats"])
    body = json.loads(capsys.readouterr().out)
    assert body["active_units"] == 0 and set(body["sources"]) == {"osu_offcampus", "pella", "krg"}
