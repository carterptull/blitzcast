"""Model-vs-market comparison wording must match the market's probability.

The real 2026-11-30 bug: the SEC title game booth said the model's 74% was
"well ahead of the market" when the market also had Georgia at 74%.
"""

import pytest

from app.services.fact_sheet import (
    GameFacts,
    TeamFacts,
    market_gap_points,
    model_vs_market,
    render_fact_sheet,
)
from app.services.narrate import (
    EXAMPLE_FACTS,
    EXAMPLE_NARRATION,
    MISMATCH_EXAMPLE_FACTS,
    MISMATCH_EXAMPLE_NARRATION,
    check_narration,
)


def _team(name, full, abbr, mascot, record="11-1"):
    return TeamFacts(
        name=name, full_name=full, abbr=abbr, mascot=mascot, record=record,
        games_this_season=12, last_game=None, streak=None, scoring=None,
        rank=None, rank_note=None, rest=None, injuries=(),
    )


UGA = _team("Georgia", "Georgia Bulldogs", "UGA", "Bulldogs")
TEX = _team("Texas", "Texas Longhorns", "TEX", "Longhorns")


def _facts(market=0.7409, spread=9.5, p=0.7405):
    return GameFacts(
        sport="CFB", home=UGA, away=TEX, home_win_prob=p, spread_home=spread, total=None,
        when="Saturday afternoon", venue=None, is_neutral_site=True, matchup_note=None,
        last_meeting=None, weather=None, factor_lines=(), market_home_prob=market,
    )


def _ok(text, facts):
    return check_narration(text, facts) is None


def test_sec_well_ahead_is_rejected():
    text = "The model puts Georgia at 74%, well ahead of the market laying 9.5 points."
    reason = check_narration(text, _facts())
    assert reason is not None
    assert "market" in reason
    assert not any(ch.isdigit() for ch in reason)


def test_more_confident_passes_when_gap_is_real():
    text = "The model puts Georgia at 74%, a touch more confident than a market laying 9.5 points."
    assert _ok(text, _facts(market=0.66))


def test_intensifier_needs_a_big_gap():
    well = "The model puts Georgia at 74%, well ahead of the market laying 9.5 points."
    plain = "The model puts Georgia at 74%, ahead of the market laying 9.5 points."
    assert not _ok(well, _facts(market=0.70))
    assert _ok(plain, _facts(market=0.70))
    assert _ok(well, _facts(market=0.62))


def test_less_confident_direction():
    less = "The model puts Georgia at 74%, less confident than the market laying 9.5 points."
    more = "The model puts Georgia at 74%, more confident than the market laying 9.5 points."
    assert _ok(less, _facts(market=0.82))
    assert not _ok(more, _facts(market=0.82))


def test_in_line_claim_needs_a_small_gap():
    text = "The model puts Georgia at 74%, right in line with the market laying 9.5 points."
    assert _ok(text, _facts())
    assert not _ok(text, _facts(market=0.62))


def test_target_model_inverts():
    text = (
        "The model puts Georgia at 74%. The market laying 9.5 points is even more bullish "
        "than the model."
    )
    assert _ok(text, _facts(market=0.82))
    assert not _ok(text, _facts(market=0.66))


def test_split_pick_rejects_less_and_same():
    # Market favors Texas; the model still picks Georgia.
    facts = _facts(market=0.45, spread=-1.5, p=0.60)
    less = "The model puts Georgia at 60%, less confident than the market."
    same = "The model puts Georgia at 60%, right in line with the market."
    more = "The model puts Georgia at 60%, more confident than the market."
    assert not _ok(less, facts)
    assert not _ok(same, facts)
    assert model_vs_market(facts) == "split"
    assert check_narration(more, facts) is None or "different" not in check_narration(more, facts)


@pytest.mark.parametrize("market", [0.45, 0.62, 0.7409, 0.82])
def test_pick_side_agreement_still_passes(market):
    text = (
        "The model likes Georgia at 74%. The betting market agrees, "
        "with Georgia favored by 9.5 points."
    )
    assert _ok(text, _facts(market=market))


def test_no_market_prob_falls_back_to_spread():
    facts = _facts(market=None)
    assert model_vs_market(facts) in {"more", "less", "same"}
    assert market_gap_points(facts) is not None


def test_no_line_has_no_relation():
    facts = _facts(market=None, spread=None)
    assert model_vs_market(facts) is None
    assert market_gap_points(facts) is None
    assert "Model vs market" not in render_fact_sheet(facts)


@pytest.mark.parametrize(
    ("market", "line"),
    [
        (0.66, "Model vs market: the model is more confident in Georgia than the market."),
        (0.82, "Model vs market: the model is less confident in Georgia than the market."),
        (0.7409, "Model vs market: the model is about as confident in Georgia as the market."),
    ],
)
def test_sheet_line_wording(market, line):
    assert line in render_fact_sheet(_facts(market=market))


def test_sheet_line_split():
    facts = _facts(market=0.45, spread=-1.5, p=0.60)
    assert "Model vs market: the model and the market pick different teams." in (
        render_fact_sheet(facts)
    )


def test_sheet_line_has_no_digits():
    for market in (0.45, 0.66, 0.7409, 0.82):
        sheet = render_fact_sheet(_facts(market=market))
        line = next(row for row in sheet.splitlines() if row.startswith("Model vs market"))
        assert not any(ch.isdigit() for ch in line)


def test_prompt_examples_still_pass():
    assert check_narration(EXAMPLE_NARRATION, EXAMPLE_FACTS) is None
    assert check_narration(MISMATCH_EXAMPLE_NARRATION, MISMATCH_EXAMPLE_FACTS) is None
    assert model_vs_market(EXAMPLE_FACTS) == "more"


def test_prompt_tells_the_booth_to_follow_the_model_vs_market_line():
    from app.services.narrate import SYSTEM_PROMPT

    assert '"Model vs market" line' in SYSTEM_PROMPT
