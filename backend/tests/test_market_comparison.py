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
    reason_category,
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
    assert _ok(more, facts)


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
        (0.69, "Model vs market: the model is more confident in Georgia than the market."),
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


# Review findings: the team named inside the comparison, negation, paraphrases.
ASM = _team("Texas A&M", "Texas A&M Aggies", "TAMU", "Aggies")


def test_naming_the_other_team_flips_the_claim():
    # Georgia is the pick; less confident in Georgia means more confident in Texas.
    less_other = "The model puts Georgia at 74%, but it is less confident in Texas than the market."
    more_other = "The model puts Georgia at 74%, and it is more confident in Texas than the market."
    assert not _ok(less_other, _facts(market=0.82))
    assert _ok(more_other, _facts(market=0.82))


def test_split_rejects_more_about_the_other_team():
    facts = _facts(market=0.45, spread=-1.5, p=0.60)
    text = "The model puts Georgia at 60%, and it is more confident in Texas than the market."
    assert not _ok(text, facts)


@pytest.mark.parametrize(
    ("text", "market"),
    [
        ("The model puts Georgia at 74%, no more confident than the market laying 9.5.", 0.62),
        ("The model puts Georgia at 74%, which is not below the market laying 9.5 points.", 0.82),
        ("The model puts Georgia at 74%, which is not in line with the market laying 9.5.", 0.7409),
        ("The model puts Georgia at 74%, and it isn't ahead of the market laying 9.5.", 0.62),
    ],
)
def test_negated_comparisons_are_rejected(text, market):
    reason = check_narration(text, _facts(market=market))
    assert reason is not None
    assert reason_category(reason) == "model vs market wrong"


def test_as_confident_as_needs_a_small_gap():
    text = "The model puts Georgia at 74%, about as confident in Georgia as the market."
    assert _ok(text, _facts())
    assert not _ok(text, _facts(market=0.59))


def test_long_and_punctuated_team_names_are_still_checked():
    facts = GameFacts(
        sport="CFB", home=ASM, away=TEX, home_win_prob=0.7405, spread_home=9.5, total=None,
        when="Saturday afternoon", venue=None, is_neutral_site=False, matchup_note=None,
        last_meeting=None, weather=None, factor_lines=(), market_home_prob=0.7409,
    )
    text = (
        "The model puts Texas A&M at 74%, more confident in the Texas A&M Aggies than "
        "the market."
    )
    assert not _ok(text, facts)


@pytest.mark.parametrize(
    "text",
    [
        "The model puts Georgia at 74%, higher on Georgia than Vegas laying 9.5 points.",
        "The model likes Georgia at 74%, and it likes Georgia more than the books do.",
    ],
)
def test_paraphrased_overclaims_are_rejected(text):
    assert not _ok(text, _facts())


@pytest.mark.parametrize(
    "text",
    [
        "The model puts Georgia at 74%, comfortably ahead of the market laying 9.5 points.",
        "The model puts Georgia at 74%, a lot more confident than the market laying 9.5 points.",
        "The model puts Georgia at 74%, substantially more confident than the market laying 9.5.",
    ],
)
def test_more_intensifiers_need_a_big_gap(text):
    assert not _ok(text, _facts(market=0.70))
    assert _ok(text, _facts(market=0.62))


def test_sheet_says_much_more_for_a_big_gap():
    assert (
        "Model vs market: the model is much more confident in Georgia than the market."
        in render_fact_sheet(_facts(market=0.62))
    )
    assert (
        "Model vs market: the model is much less confident in Georgia than the market."
        in render_fact_sheet(_facts(market=0.86))
    )


def test_moneyline_that_disagrees_with_the_spread_is_not_used():
    # Spread: Georgia favored by 0.5; moneyline: Texas 58%. Model: Texas 53%.
    facts = _facts(market=0.42, spread=0.5, p=0.47)
    gap = market_gap_points(facts)
    assert gap is not None and gap > 0
    assert model_vs_market(facts) == "split"


def test_comparison_rejections_have_a_fixed_label():
    reason = check_narration(
        "The model puts Georgia at 74%, well ahead of the market laying 9.5 points.", _facts()
    )
    assert reason_category(reason) == "model vs market wrong"


def test_the_sheets_own_behind_the_models_number_is_not_a_comparison():
    text = (
        "Defense is the big reason behind the model's 74% lean on Georgia. "
        "Georgia is favored by 9.5 points."
    )
    for market in (0.7409, 0.82):
        assert _ok(text, _facts(market=market))


@pytest.mark.parametrize(
    "text",
    [
        "The model puts Georgia at 74%, well ahead of a 9.5-point spread.",
        "The model puts Georgia at 74%, well above the 9.5-point line.",
        "The model puts Georgia at 74%, well ahead of where the market has Georgia laying 9.5.",
        "The model puts Georgia at 74%, more optimistic than the 9.5-point line.",
    ],
)
def test_number_modified_targets_are_checked(text):
    assert not _ok(text, _facts())


def test_still_true_drops_the_stored_sec_overclaim():
    from app.jobs.predict_week import still_true

    stored = "The model puts Georgia at 74%, well ahead of the market laying 9.5 points."
    assert not still_true(stored, _facts())


def test_nfl_sheet_line_reads_with_an_article():
    pit = _team("Steelers", "Pittsburgh Steelers", "PIT", None, record="8-3")
    cle = _team("Browns", "Cleveland Browns", "CLE", None, record="3-8")
    facts = GameFacts(
        sport="NFL", home=pit, away=cle, home_win_prob=0.74, spread_home=6.5, total=None,
        when="Sunday afternoon", venue=None, is_neutral_site=False, matchup_note=None,
        last_meeting=None, weather=None, factor_lines=(), market_home_prob=0.69,
    )
    assert (
        "Model vs market: the model is more confident in the Steelers than the market."
        in render_fact_sheet(facts)
    )


@pytest.mark.parametrize(
    "text",
    [
        "The model puts Georgia at 74%, more confident in Georgia over Texas than the market.",
        "The model puts Georgia at 74%, more confident in Georgia against the Longhorns than "
        "the market.",
        "The model puts Georgia at 74%, and it likes Georgia over Texas more than the market.",
    ],
)
def test_both_teams_named_goes_by_the_team_compared(text):
    assert _ok(text, _facts(market=0.69))
    assert not _ok(text, _facts(market=0.80))


def test_shared_prefix_names_resolve_to_the_longer_name():
    # Texas is the home pick against Texas A&M: "in Texas A&M" is about the other team.
    facts = GameFacts(
        sport="CFB", home=TEX, away=ASM, home_win_prob=0.7405, spread_home=9.5, total=None,
        when="Saturday afternoon", venue=None, is_neutral_site=False, matchup_note=None,
        last_meeting=None, weather=None, factor_lines=(), market_home_prob=0.69,
    )
    about_other = "The model puts Texas at 74%, more confident in Texas A&M than the market."
    about_pick = "The model puts Texas at 74%, more confident in Texas than the market."
    assert not _ok(about_other, facts)
    assert _ok(about_pick, facts)


def test_negated_prose_behind_the_model_is_not_a_comparison():
    text = (
        "There is no secret behind the model's 74% lean on Georgia. "
        "Georgia is favored by 9.5 points."
    )
    assert _ok(text, _facts(market=0.82))


def test_weather_forecast_is_not_the_model():
    text = (
        "The model puts Georgia at 74%, more confident than the market laying 9.5 points. "
        "Georgia plays close to the forecast."
    )
    assert _ok(text, _facts(market=0.69))
