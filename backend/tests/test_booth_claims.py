"""Claims the 2026-12-15 check found live: a title-game loss called a bowl loss, the
wrong team called the higher seed, a win "on a bye week", a model percentage given
to the market, and two template openers ("In the The ...", "Las Vegas" with no line)."""

from app.services.fact_sheet import render_fact_sheet
from app.services.fallback_narration import fallback_narration, fallback_reason
from app.services.narrate import check_narration, reason_category
from tests.test_narrate import RAMS_AT_LAC, _facts, _team

UNT = _team(
    "North Texas", "North Texas Mean Green", "UNT", "Mean Green", record="8-5",
    last_game="lost to UTSA 39-38 on the road in the American Championship",
)
BUF = _team(
    "Buffalo", "Buffalo Bulls", "BUF", "Bulls", record="9-4",
    last_game="lost to Toledo 17-16 at home in the MAC Championship",
)
FRISCO = _facts(
    UNT, BUF, 0.78, 12.5, is_neutral_site=True,
    occasion="Frisco Football Classic, neutral site",
    matchup_note="Frisco Football Classic, neutral site",
)
FRISCO_BASE = "Our model backs North Texas at 78%, with North Texas favored by 12.5."


def test_title_game_losses_called_bowl_losses_fail():
    """The live Frisco text: both teams lost conference title games, not bowls."""
    for claim in (
        "North Texas and Buffalo both want to bounce back from bowl-game losses.",
        "North Texas is coming off a bowl loss.",
        "Buffalo is fresh off a bowl game defeat.",
    ):
        reason = check_narration(f"{FRISCO_BASE} {claim}", FRISCO)
        assert reason and "bowl" in reason, claim
        assert reason_category(reason) == "bowl claim wrong"


def test_bowl_talk_about_this_game_still_passes():
    """Only a past bowl result is checked: this game being a bowl is fine to say."""
    for claim in (
        "A bowl win would cap the season for North Texas.",
        "North Texas wants a bowl win here.",
    ):
        assert check_narration(f"{FRISCO_BASE} {claim}", FRISCO) is None, claim


def test_a_real_bowl_last_game_may_be_called_one():
    from dataclasses import replace

    bowl = replace(
        FRISCO,
        home=replace(UNT, last_game="lost to Ohio 30-27 at a neutral site in the Rose Bowl"),
    )
    assert check_narration(f"{FRISCO_BASE} North Texas is coming off a bowl loss.", bowl) is None


def test_bowl_result_must_match_the_team_and_the_outcome():
    """Security review: only North Texas played a bowl, and it lost (v1.3.3)."""
    from dataclasses import replace

    bowl = replace(
        FRISCO,
        home=replace(UNT, last_game="lost to Ohio 30-27 at a neutral site in the Rose Bowl"),
    )
    for claim in (
        "Buffalo is coming off a bowl loss.",
        "North Texas is coming off a bowl win.",
        "North Texas and Buffalo both bounce back from bowl-game losses.",
        "Both teams bounce back from bowl losses.",
    ):
        reason = check_narration(f"{FRISCO_BASE} {claim}", bowl)
        assert reason and "bowl" in reason, claim


def test_bowling_green_is_not_a_bowl():
    from dataclasses import replace

    facts = replace(FRISCO, away=replace(BUF, last_game="lost to Bowling Green 31-20 at home"))
    reason = check_narration(f"{FRISCO_BASE} Buffalo is coming off a bowl loss.", facts)
    assert reason and "bowl" in reason


IU = _team("Indiana", "Indiana Hoosiers", "IU", "Hoosiers", record="11-2", seed=9, rank=8)
BYU = _team(
    "BYU", "Brigham Young Cougars", "BYU", "Cougars", record="10-2", seed=8, rank=10,
    last_game="beat Cincinnati 42-10 at home", rest="coming off a bye",
)
# IU (9) at BYU (8): the model leans Indiana 53%, BYU is favored by 1.5.
CFP = _facts(
    BYU, IU, 0.4733, 1.5,
    occasion="College Football Playoff first round",
    matchup_note="College Football Playoff first round",
)
CFP_BASE = "Our model leans Indiana at 53%, even with BYU favored by 1.5."


def test_wrong_team_called_the_higher_seed_fails():
    """The live IU at BYU text: No. 8 BYU is the higher seed, not No. 9 Indiana."""
    for claim in (
        "Indiana's the higher seed at 9, ranked 8th.",
        "Indiana is the higher seed.",
        "BYU is the lower seed.",
        "The higher-seeded Indiana travels.",
        "Indiana has the better seed.",
    ):
        reason = check_narration(f"{CFP_BASE} {claim}", CFP)
        assert reason and "seed" in reason, claim
        assert reason_category(reason) == "seed comparison wrong"


def test_right_team_called_the_higher_seed_passes():
    for claim in (
        "BYU is the higher seed.",
        "Indiana is the lower seed.",
        "The higher-seeded BYU hosts.",
        "Indiana has the worse seed.",
    ):
        assert check_narration(f"{CFP_BASE} {claim}", CFP) is None, claim


def test_seed_phrase_after_the_object_is_said_of_the_subject():
    """Code review: "X visits Y as the higher seed" is about X, and a pronoun carries
    the subject from the previous sentence."""
    for claim in (
        "Indiana visits BYU as the higher seed.",
        "Indiana travels west. It is the higher seed.",
    ):
        reason = check_narration(f"{CFP_BASE} {claim}", CFP)
        assert reason and "seed" in reason, claim
    assert check_narration(f"{CFP_BASE} BYU hosts Indiana as the higher seed.", CFP) is None


def test_seed_comparison_without_seeds_fails():
    """NFL sheets carry no seeds, so a higher-seed claim cannot be backed."""
    text = "Our model gives the Chargers 58%, the higher seed at home."
    reason = check_narration(text, RAMS_AT_LAC)
    assert reason and "seed" in reason


def test_sheet_names_the_higher_seed():
    sheet = render_fact_sheet(CFP)
    assert "Higher seed: BYU" in sheet
    assert "Higher seed" not in render_fact_sheet(FRISCO)


def test_a_result_on_a_bye_week_fails():
    """The live text: BYU beat Cincinnati 42-10, then had its bye."""
    reason = check_narration(
        f"{CFP_BASE} BYU just dominated Cincinnati 42-10 on a bye week.", CFP
    )
    assert reason and "bye" in reason
    assert reason_category(reason) == "bye claim"


def test_coming_off_a_bye_passes():
    text = f"{CFP_BASE} BYU beat Cincinnati 42-10 and is coming off a bye."
    assert check_narration(text, CFP) is None


NYG = _team("Giants", "New York Giants", "NYG", "Giants", record="7-5-1")
CLE = _team("Browns", "Cleveland Browns", "CLE", "Browns", record="8-5")
# The live CLE at NYG text: 59% is the model's number; the market's is 57%.
GIANTS = _facts(NYG, CLE, 0.5927, 2.5, sport="NFL")


def test_model_percentage_given_to_the_market_fails():
    for text in (
        "The market and our model both like the Giants at 59%, laying 2.5 points.",
        "Our model and the market both have the Giants at 59%.",
        "The market has the Giants at 59%.",
        "The odds give the Giants 59%.",
        "Even the bettors have the Giants at 59%.",
        "The market and our model agree on the Giants at 59%.",
        "The market, like our model, has the Giants at 59%.",
        "The spread implies the Giants at 59%.",
    ):
        reason = check_narration(text, GIANTS)
        assert reason and "market" in reason, text
        assert reason_category(reason) == "market percentage"


def test_model_percentage_beside_market_talk_passes():
    for text in (
        "Our model likes the Giants at 59%, with the Giants favored by 2.5.",
        "The market favors the Giants by 2.5, and our model has them at 59%.",
        "Against all odds, the Giants sit at 59% in our model, laying 2.5 points.",
        # A live preview: the 59% is plainly the model's.
        "The betting market has the Giants as a 2.5-point favorite, and our model agrees, "
        "backing the Giants at 59%.",
        "The Giants are favored by 2.5 and want a place in the record books: 59% in our model.",
    ):
        assert check_narration(text, GIANTS) is None, text


def test_las_vegas_in_a_name_is_not_the_market():
    facts = _facts(
        MISS, USC, 0.4642, -1.5, is_neutral_site=True, venue="Allegiant Stadium in Las Vegas",
        occasion="Las Vegas Bowl, neutral site", matchup_note="Las Vegas Bowl, neutral site",
    )
    text = "Our model backs USC, favored by 1.5. In the Las Vegas Bowl, USC gets 54%."
    assert check_narration(text, facts) is None


ARIZ = _team("Arizona", "Arizona Wildcats", "ARIZ", "Wildcats", record="9-3")
DUKE = _team("Duke", "Duke Blue Devils", "DUKE", "Blue Devils", record="7-5")


def test_template_does_not_double_the_article():
    """"In the The Onion Holiday Bowl" was live; the event's own "The" stands alone."""
    facts = _facts(
        ARIZ, DUKE, 0.71, 4.5, is_neutral_site=True, venue="Snapdragon Stadium in San Diego",
        occasion="The Onion Holiday Bowl, neutral site",
        matchup_note="The Onion Holiday Bowl, neutral site",
    )
    text = fallback_narration(facts)
    assert text.startswith("In The Onion Holiday Bowl, ")
    assert "the The" not in text
    assert fallback_reason(text, facts) is None


MISS = _team(
    "Ole Miss", "Ole Miss Rebels", "MISS", "Rebels", record="8-4",
    last_game="beat Mississippi State 31-20 at home",
)
USC = _team(
    "USC", "USC Trojans", "USC", "Trojans", record="9-3",
    last_game="beat UCLA 27-24 on the road",
)


def test_las_vegas_bowl_with_no_line_keeps_the_full_template():
    """The live Las Vegas Bowl text was one sentence: the event name says "Vegas"
    and no line is posted, so the opener drops the name, as it drops the venue."""
    facts = _facts(
        MISS, USC, 0.4642, None, is_neutral_site=True, venue="Allegiant Stadium in Las Vegas",
        occasion="Las Vegas Bowl, neutral site", matchup_note="Las Vegas Bowl, neutral site",
    )
    text = fallback_narration(facts)
    assert "Vegas" not in text
    assert len(text.split(". ")) >= 3
    assert fallback_reason(text, facts) is None


def test_las_vegas_bowl_with_a_line_names_the_bowl():
    facts = _facts(
        MISS, USC, 0.4642, -1.5, is_neutral_site=True, venue="Allegiant Stadium in Las Vegas",
        occasion="Las Vegas Bowl, neutral site", matchup_note="Las Vegas Bowl, neutral site",
    )
    assert fallback_narration(facts).startswith("In the Las Vegas Bowl, ")
