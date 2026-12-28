from datetime import datetime, timezone
from types import SimpleNamespace

from core.live_research_engine import LiveResearchEngine


def make_snapshot(snapshot_id, ce_ltp=100, pe_ltp=100, spot=25000, quote_symbol="NIFTY 50"):
    now = datetime.now(timezone.utc).isoformat()

    quote = SimpleNamespace(
        symbol=quote_symbol,
        ltp=spot,
    )

    ce = SimpleNamespace(
        symbol="NIFTY_TEST_CE",
        strike=25000.0,
        option_type="CE",
        expiry="2026-12-29",
        ltp=ce_ltp,
        open_interest=1000,
        volume=500,
    )

    pe = SimpleNamespace(
        symbol="NIFTY_TEST_PE",
        strike=25000.0,
        option_type="PE",
        expiry="2026-12-29",
        ltp=pe_ltp,
        open_interest=1200,
        volume=600,
    )

    statuses = {
        "quotes": SimpleNamespace(
            success=True,
            fetched_at=now,
        ),
        "option_chain": SimpleNamespace(
            success=True,
            fetched_at=now,
        ),
        "positions": SimpleNamespace(
            success=False,
            fetched_at=None,
        ),
    }

    return SimpleNamespace(
        snapshot_id=snapshot_id,
        created_at=now,
        quotes=[quote],
        option_chain=[ce, pe],
        positions=None,
        dataset_status=statuses,
        all_successful=False,
    )


def test_first_snapshot_is_baseline_only():
    engine = LiveResearchEngine(api_poll_interval_seconds=2.5)

    result = engine.process_snapshot(make_snapshot(1))

    assert result["status"] == "BASELINE"
    assert result["classification"] is None
    assert result["observation_type"] == "BASELINE"


def test_unchanged_snapshot_does_not_count_as_new_observation():
    engine = LiveResearchEngine()

    engine.process_snapshot(make_snapshot(1))
    result = engine.process_snapshot(make_snapshot(2))

    assert result["status"] == "LIVE"
    assert result["observation_type"] == "UNCHANGED_DATA"
    assert result["changed_data_observations"] == 0
    assert result["snapshot_persistence_count"] == 2


def test_changed_ce_up_pe_down_is_classified():
    engine = LiveResearchEngine()

    engine.process_snapshot(make_snapshot(1, ce_ltp=100, pe_ltp=100))
    result = engine.process_snapshot(make_snapshot(2, ce_ltp=105, pe_ltp=95))

    assert result["observation_type"] == "CHANGED_DATA"
    assert result["pair_results"][0]["classification"] == "CE_UP_PE_DOWN"
    assert result["pair_results"][0]["CE_PREMIUM_CHANGE"] == 5
    assert result["pair_results"][0]["PE_PREMIUM_CHANGE"] == -5
    assert result["changed_data_observations"] == 1


def test_failed_quote_dataset_suspends_research():
    engine = LiveResearchEngine()
    engine.process_snapshot(make_snapshot(1))

    snapshot = make_snapshot(2)
    snapshot.dataset_status["quotes"] = SimpleNamespace(
        success=False,
        fetched_at=None,
    )
    snapshot.quotes = None

    result = engine.process_snapshot(snapshot)

    assert result["status"] == "SUSPENDED"
    assert result["classification"] is None
    assert "quote" in result["message"].lower()


def test_failed_positions_dataset_does_not_suspend_research():
    engine = LiveResearchEngine()

    engine.process_snapshot(make_snapshot(1))
    result = engine.process_snapshot(
        make_snapshot(2, ce_ltp=105, pe_ltp=95)
    )

    assert result["status"] == "LIVE"
    assert result["observation_type"] == "CHANGED_DATA"


def test_duplicate_snapshot_id_is_not_processed_twice():
    engine = LiveResearchEngine()

    first = engine.process_snapshot(make_snapshot(1))
    second = engine.process_snapshot(make_snapshot(1, ce_ltp=110, pe_ltp=90))

    assert first == second
    assert second["status"] == "BASELINE"


def test_unchanged_snapshot_retains_previous_classification():
    engine = LiveResearchEngine()

    engine.process_snapshot(make_snapshot(1, ce_ltp=100, pe_ltp=100))
    changed = engine.process_snapshot(
        make_snapshot(2, ce_ltp=105, pe_ltp=95)
    )
    unchanged = engine.process_snapshot(
        make_snapshot(3, ce_ltp=105, pe_ltp=95)
    )

    assert changed["dominant_category"] == "CE_UP_PE_DOWN"
    assert unchanged["dominant_category"] == "CE_UP_PE_DOWN"
    assert unchanged["classification_is_new"] is False
    assert unchanged["observation_type"] == "UNCHANGED_DATA"


def test_plurality_tie_is_reported_as_tied():
    engine = LiveResearchEngine()
    first = make_snapshot(1)
    first.option_chain.extend([
        SimpleNamespace(
            symbol="NIFTY_TEST_CE_2",
            strike=25100.0,
            option_type="CE",
            expiry="2026-12-29",
            ltp=100,
            open_interest=1000,
            volume=500,
        ),
        SimpleNamespace(
            symbol="NIFTY_TEST_PE_2",
            strike=25100.0,
            option_type="PE",
            expiry="2026-12-29",
            ltp=100,
            open_interest=1200,
            volume=600,
        ),
    ])
    engine.process_snapshot(first)

    second = make_snapshot(2, ce_ltp=105, pe_ltp=95)
    second.option_chain.extend([
        SimpleNamespace(
            symbol="NIFTY_TEST_CE_2",
            strike=25100.0,
            option_type="CE",
            expiry="2026-12-29",
            ltp=95,
            open_interest=1000,
            volume=501,
        ),
        SimpleNamespace(
            symbol="NIFTY_TEST_PE_2",
            strike=25100.0,
            option_type="PE",
            expiry="2026-12-29",
            ltp=105,
            open_interest=1200,
            volume=601,
        ),
    ])

    result = engine.process_snapshot(second)

    assert result["category_counts"]["CE_UP_PE_DOWN"] == 1
    assert result["category_counts"]["CE_DOWN_PE_UP"] == 1
    assert result["dominant_category"] == "TIED"
    assert result["classification_is_new"] is True
    assert result["changed_data_observations"] == 1


def test_all_configured_nifty_aliases_are_accepted():
    aliases = ("NIFTY", "NIFTY 50", "Nifty 50-IN")

    for index, alias in enumerate(aliases, start=1):
        engine = LiveResearchEngine(
            canonical_spot_symbol="NIFTY 50",
            spot_symbol_aliases=aliases,
        )
        result = engine.process_snapshot(
            make_snapshot(index, quote_symbol=alias)
        )
        assert result["status"] == "BASELINE", alias


def test_nifty_alias_matching_is_case_insensitive():
    engine = LiveResearchEngine(
        canonical_spot_symbol="NIFTY 50",
        spot_symbol_aliases=("NIFTY", "NIFTY 50", "Nifty 50-IN"),
    )

    result = engine.process_snapshot(
        make_snapshot(1, quote_symbol="nIfTy 50-iN")
    )

    assert result["status"] == "BASELINE"


def test_unconfigured_spot_symbol_is_rejected():
    engine = LiveResearchEngine(
        canonical_spot_symbol="NIFTY 50",
        spot_symbol_aliases=("NIFTY", "NIFTY 50", "Nifty 50-IN"),
    )

    result = engine.process_snapshot(
        make_snapshot(1, quote_symbol="BANKNIFTY")
    )

    assert result["status"] == "SUSPENDED"
    assert "Valid NIFTY spot LTP not found" in result["message"]
