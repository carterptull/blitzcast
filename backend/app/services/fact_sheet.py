"""Pre-game fact sheet for narration. Every fact the narrator may state is
rendered here in plain words, from data strictly before kickoff, so each claim
in the narration can be checked against it."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SPORT_CFB, SPORT_NFL, Game, Injury, Team, Weather
from app.postseason import CFP_ROUND_WORDS, SEASON_POSTSEASON
from app.services.predictions import (
    latest_odds_by_game,
    postseason_record_string,
    record_string,
    season_games_before,
)
from data_pipeline.team_names import nickname
from ml.features import DEFAULT_POSITION_WEIGHT, POSITION_WEIGHTS
from ml.features import market_home_prob as market_prob_from

ET = ZoneInfo("America/New_York")
NARRATED_INJURY_STATUSES = {"out", "doubtful"}
MAX_INJURIES_PER_TEAM = 3

FACTOR_PHRASES = {
    "elo_diff": "season-long team strength rating",
    "epa_off_diff": "offensive efficiency over the last 5 games",
    "epa_def_diff": "defensive efficiency over the last 5 games",
    "point_margin_diff": "point differential over the last 5 games",
    "win_pct_diff": "win rate over the last 5 games",
    "turnover_diff_diff": "turnover margin over the last 3 games",
    "rest_diff": "rest advantage",
    "off_bye_diff": "coming off a bye",
    "short_week_diff": "short-week fatigue",
    "b2b_road_diff": "back-to-back road trips",
    "qb_out_diff": "quarterback availability",
    "injury_sev_diff": "overall injury report",
    "is_divisional": "division familiarity",
    "temp_f": "kickoff temperature",
    "wind_mph": "wind",
    "precip": "precipitation",
    "tier_diff": "FBS versus FCS class gap",
    "poll_strength_diff": "AP poll standing",
}
CFB_PHRASE_OVERRIDES = {"is_divisional": "conference familiarity"}
MARKET_FEATURES = {"market_spread_home", "market_home_prob"}
# Rolling windows that span the season boundary until a team has played this many games.
FORM_WINDOWS = {
    "epa_off_diff": 5, "epa_def_diff": 5, "point_margin_diff": 5,
    "win_pct_diff": 5, "turnover_diff_diff": 3,
}


@dataclass(frozen=True)
class TeamFacts:
    name: str
    full_name: str
    abbr: str
    mascot: str | None
    record: str
    games_this_season: int
    last_game: str | None
    streak: str | None
    scoring: str | None
    rank: int | None
    rank_note: str | None
    rest: str | None
    injuries: tuple[str, ...]
    seed: int | None = None
    postseason_record: str | None = None


@dataclass(frozen=True)
class GameFacts:
    sport: str
    home: TeamFacts
    away: TeamFacts
    home_win_prob: float
    spread_home: float | None
    total: float | None
    when: str
    venue: str | None
    is_neutral_site: bool
    matchup_note: str | None
    last_meeting: str | None
    weather: str | None
    factor_lines: tuple[str, ...]
    poll_available: bool = False
    occasion: str | None = None
    stakes: str | None = None
    # De-vigged market probability for the home team, the number the site shows
    # beside the model's. Only set when a spread is narrated.
    market_home_prob: float | None = None


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


_SAFE_PUNCTUATION = set(".'&()-")
_APOSTROPHES = set("‘’ʻʼ`")


def _clean(value: str | None, max_len: int) -> str | None:
    """Feed text (names, venues, conferences) as one plain line: letters,
    digits, spaces and . ' & ( ) - only. Control and format characters are
    dropped, any other symbol becomes a space. None when nothing is left."""
    if value is None:
        return None
    out = []
    for ch in unicodedata.normalize("NFKC", str(value)):
        if ch.isspace():
            out.append(" ")
        elif unicodedata.category(ch) in ("Cc", "Cf"):
            continue
        elif ch in _APOSTROPHES:
            out.append("'")
        elif ch.isalnum() or ch in _SAFE_PUNCTUATION:
            out.append(ch)
        else:
            out.append(" ")
    text = " ".join("".join(out).split())[:max_len].strip()
    return text if any(ch.isalnum() for ch in text) else None


# A score, record or streak inside a team's feed text would back a claim.
_SCORE_OR_STREAK_RE = re.compile(
    r"\d+-\d+(?:-\d+)?|\b(?:won|lost)\s+\d+\s+straight\b", re.IGNORECASE
)


def _without_scores(text: str | None) -> str | None:
    if text is None:
        return None
    text = " ".join(_SCORE_OR_STREAK_RE.sub(" ", text).split())
    return text if any(ch.isalnum() for ch in text) else None


_LINK_WORD_RE = re.compile(r"\b(?:dot|com|net|org|www|https?|hxxps?)\b", re.IGNORECASE)
_AD_WORD_RE = re.compile(
    r"\b(?:free|picks|call|text|click|visit|bet|promo|bonus|sponsor|subscribe|follow)\b",
    re.IGNORECASE,
)
_NUMBER_WORD_RE = re.compile(
    r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|hundred|thousand)\b",
    re.IGNORECASE,
)
_PLACE_WORD_RE = re.compile(r"(?<![\w'])[^\W\d_][\w']*")
_FUNCTION_WORDS = {
    "of", "at", "the", "and", "in", "de", "la", "del", "on", "du", "von", "van", "le", "y",
    "a", "&",
}


def _reads_like_a_name(text: str) -> bool:
    """False for a link word, an ad word, a run of 3+ digits, more than 4 digits
    in all (a spaced or punctuated phone number), 3+ number words, or a
    lowercase word other than a function word ("of", "de"). Real names are
    Title Case."""
    if _LINK_WORD_RE.search(text) or _AD_WORD_RE.search(text) or re.search(r"\d{3,}", text):
        return False
    if sum(ch.isdigit() for ch in text) > 4:
        return False
    if len(_NUMBER_WORD_RE.findall(text)) >= 3:
        return False
    words = _PLACE_WORD_RE.findall(text)
    return not any(w[0].islower() and w not in _FUNCTION_WORDS for w in words)


def _place(value: str | None, max_len: int) -> str | None:
    """A cleaned venue, city, conference, division or player name, or None when
    it does not read like a name."""
    text = _clean(value, max_len)
    return text if text is not None and _reads_like_a_name(text) else None


def _team_text(value: str | None, max_len: int) -> str | None:
    """A cleaned team name, mascot or abbreviation, or None when it does not
    read like a name. Any score or streak left in it is dropped."""
    text = _clean(value, max_len)
    if text is None or not _reads_like_a_name(text):
        return None
    return _without_scores(text)


def _team_name(team: Team) -> str:
    name = _team_text(team.name, 60) or _team_text(team.abbr, 16)
    if name is None:
        raise ValueError("team has no usable name")
    return name


def _short_name(team: Team) -> str:
    return nickname(_team_name(team)) if team.sport == SPORT_NFL else _team_name(team)


def _opponent_ref(team: Team) -> str:
    return f"the {_short_name(team)}" if team.sport == SPORT_NFL else _short_name(team)


def _scores(g: Game, team_id: int) -> tuple[int, int]:
    home = g.home_team_id == team_id
    return (g.home_score, g.away_score) if home else (g.away_score, g.home_score)


def _result_phrase(g: Game, team_id: int) -> str:
    own, opp = _scores(g, team_id)
    opponent = g.away_team if g.home_team_id == team_id else g.home_team
    if g.is_neutral_site:
        where = "at a neutral site"
    else:
        where = "at home" if g.home_team_id == team_id else "on the road"
    # A title, bowl or playoff game says so, so a bowl preview never has to guess.
    event = _occasion_name(g)
    if event:
        where = f"{where} in {event_phrase(event)}"
    if own > opp:
        return f"beat {_opponent_ref(opponent)} {own}-{opp} {where}"
    if own < opp:
        return f"lost to {_opponent_ref(opponent)} {opp}-{own} {where}"
    return f"tied {_opponent_ref(opponent)} {own}-{opp} {where}"


def _streak(games: list[Game], team_id: int) -> str | None:
    outcomes = []
    for g in games:
        own, opp = _scores(g, team_id)
        outcomes.append("W" if own > opp else "L" if own < opp else "T")
    if not outcomes or outcomes[-1] == "T":
        return None
    last, run = outcomes[-1], 0
    for o in reversed(outcomes):
        if o != last:
            break
        run += 1
    if run < 2:
        return None
    return f"{'won' if last == 'W' else 'lost'} {run} straight"


def _scoring(games: list[Game], team_id: int) -> str | None:
    recent = games[-3:]
    if len(recent) < 2:
        return None
    pf = sum(_scores(g, team_id)[0] for g in recent) / len(recent)
    pa = sum(_scores(g, team_id)[1] for g in recent) / len(recent)
    return f"averaging {pf:.1f} points and allowing {pa:.1f} over the last {len(recent)} games"


def _rest(db: Session, team_id: int, game: Game) -> str | None:
    prev = db.scalar(
        select(Game.game_date)
        .where(
            Game.sport == game.sport,
            Game.game_date < game.game_date,
            Game.home_score.is_not(None),
            Game.away_score.is_not(None),
            (Game.home_team_id == team_id) | (Game.away_team_id == team_id),
        )
        .order_by(Game.game_date.desc())
        .limit(1)
    )
    if prev is None:
        return None
    days = (game.game_date - prev).days
    if days <= 5:
        return "on a short week"
    if 13 <= days <= 21:
        return "coming off a bye"
    return None


def _injuries(db: Session, game: Game, team_id: int) -> tuple[str, ...]:
    if game.sport != SPORT_NFL:
        return ()
    rows = db.scalars(
        select(Injury).where(Injury.game_id == game.game_id, Injury.team_id == team_id)
    ).all()
    listed = []
    for r in rows:
        status = (r.status or "").lower()
        name = _place(r.player_name, 80)
        if status in NARRATED_INJURY_STATUSES and name:
            listed.append((name, _clean(r.position, 6), status.title()))
    listed.sort(
        key=lambda r: -POSITION_WEIGHTS.get((r[1] or "").upper(), DEFAULT_POSITION_WEIGHT)
    )
    return tuple(
        f"{name}{f' ({position})' if position else ''} is listed {status}"
        for name, position, status in listed[:MAX_INJURIES_PER_TEAM]
    )


def _rank_note(team_id: int, ranks: dict[int, int], prev_ranks: dict[int, int]) -> str | None:
    rank, prev = ranks.get(team_id), prev_ranks.get(team_id)
    if rank is None or not prev_ranks:
        return None
    if prev is None:
        return "new to the poll this week"
    if rank < prev:
        return f"up from #{prev}"
    if rank > prev:
        return f"down from #{prev}"
    return "holding steady"


def _team_facts(db, game, team, ranks, prev_ranks) -> TeamFacts:
    games = season_games_before(db, team.team_id, game)
    is_nfl = team.sport == SPORT_NFL
    name = _team_name(team)
    mascot = _team_text(team.mascot, 40)
    full_name = name if is_nfl else f"{name} {mascot or ''}".strip()
    return TeamFacts(
        name=_short_name(team),
        full_name=full_name,
        abbr=_team_text(team.abbr, 16) or name,
        mascot=nickname(name) if is_nfl else mascot,
        record=record_string(games, team.team_id),
        postseason_record=postseason_record_string(games, team.team_id),
        seed=game.home_seed if team.team_id == game.home_team_id else game.away_seed,
        games_this_season=len(games),
        last_game=_result_phrase(games[-1], team.team_id) if games else None,
        streak=_streak(games, team.team_id),
        scoring=_scoring(games, team.team_id),
        rank=ranks.get(team.team_id),
        rank_note=_rank_note(team.team_id, ranks, prev_ranks),
        rest=_rest(db, team.team_id, game),
        injuries=_injuries(db, game, team.team_id),
    )


def _when(game: Game) -> str:
    if game.kickoff_time is None:
        return f"{game.game_date.strftime('%A')}, kickoff time to be announced"
    local = _utc(game.kickoff_time).astimezone(ET)
    window = "morning" if local.hour < 12 else "afternoon" if local.hour < 17 else "night"
    return f"{local.strftime('%A')} {window}"


def _venue(game: Game) -> str | None:
    if game.stadium is not None:
        name, city = _place(game.stadium.name, 80), _place(game.stadium.city, 60)
        if name and city:
            return f"{name} in {city}"
        return name
    return _place(game.venue_name, 80)


_ADVANCE = "Win and advance; lose and the season ends"
_STAKES = {
    "wild_card": _ADVANCE, "divisional": _ADVANCE, "conference": _ADVANCE,
    "cfp_first_round": _ADVANCE, "cfp_quarterfinal": _ADVANCE, "cfp_semifinal": _ADVANCE,
    "cfp_other": _ADVANCE,
    "super_bowl": "Winner wins the Super Bowl",
    "cfp_championship": "Winner is the national champion",
}


_EVENT_FUNCTION_WORDS = _FUNCTION_WORDS | {"to", "for", "by"}


def _event_text(raw: str | None, require_bowl: bool = True) -> str | None:
    """A feed event name, safe for the fact sheet: scores and any word holding a digit
    are dropped (no feed number may back a claim), then it must pass the ingest cleaner
    and read like a Title Case name (no instruction-like prose)."""
    if not raw:
        return None
    from app.postseason import clean_event_name

    text = _without_scores(raw)
    if not text:
        return None
    # A bare number is part of the name ("68 Ventures Bowl"): without it the name is wrong.
    if any(w.isdigit() for w in text.split()):
        return None
    text = " ".join(w for w in text.split() if not any(ch.isdigit() for ch in w))
    text = clean_event_name(text)
    # Normalizing can make digits ("½" becomes "1⁄2"), so check again after cleaning.
    if not text or any(ch.isdigit() for ch in text):
        return None
    for word in _PLACE_WORD_RE.findall(text):
        if word[0].islower() and word not in _EVENT_FUNCTION_WORDS:
            return None
    # Title games and NFL rounds are named from our own data, so feed text only
    # ever names a bowl: anything else is not let into the prompt.
    if require_bowl and not text.endswith(("Bowl", "Classic")):
        return None
    return text


def _bowl_part(raw_event: str | None) -> str | None:
    """'Rose Bowl' from 'Rose Bowl, CFP Quarterfinal'; None when the name is not a bowl.
    Split before cleaning: _clean() turns the comma into a space."""
    if not raw_event:
        return None
    head = _event_text(raw_event.split(",")[0])
    return head if head and head.endswith("Bowl") else None


def event_phrase(name: str) -> str:
    """'the Rose Bowl', but 'Super Bowl LXI' and 'The Onion Holiday Bowl' as they are."""
    return name if name.startswith(("Super Bowl", "The ")) else f"the {name}"


def _occasion(game: Game) -> str | None:
    text = _occasion_name(game)
    return f"{text}, neutral site" if text and game.is_neutral_site else text


def _occasion_name(game: Game) -> str | None:
    """Built only from our own round and cleaned event fields."""
    # NFL names are ours (nfl_event_name); only CFB names come from the feed.
    event = _event_text(game.event_name, require_bowl=game.sport != SPORT_NFL)
    round_ = game.round
    if round_ == "conf_championship":
        # A score in a feed conference name must not back a claim from the Last game line.
        conference = _without_scores(_place(game.home_team.conference, 40))
        event = f"{conference} Championship" if conference else event
    if not round_ or not event and round_ not in CFP_ROUND_WORDS:
        return None
    if round_ in ("wild_card", "divisional"):
        text = f"{event} playoff game"
    elif round_ == "conference":
        text = f"{event} game"
    elif round_ in CFP_ROUND_WORDS or round_ == "cfp_other":
        words = CFP_ROUND_WORDS.get(round_)
        cfp = "College Football Playoff" + (f" {words}" if words else "")
        bowl = _bowl_part(game.event_name)
        text = f"{bowl}, {cfp}" if bowl else cfp
    else:
        text = event
    return text


def _stakes(game: Game) -> str | None:
    return _STAKES.get(game.round or "")


def _matchup_note(game: Game) -> str | None:
    if game.season_type == SEASON_POSTSEASON:
        return _occasion(game)
    home_conf = _place(game.home_team.conference, 40)
    away_conf = _place(game.away_team.conference, 40)
    division = _place(game.home_team.division, 10)
    if game.sport == SPORT_NFL:
        if not (home_conf and away_conf):
            return None
        if game.is_divisional and division:
            return f"{home_conf} {division} division game"
        if home_conf == away_conf:
            return f"{home_conf} matchup"
        return f"{away_conf} versus {home_conf} interconference game"
    if game.is_divisional and home_conf:
        return f"{home_conf} conference game"
    if home_conf and away_conf and home_conf != away_conf:
        return f"nonconference game, {away_conf} at {home_conf}"
    return None


def _last_meeting(db: Session, game: Game) -> str | None:
    pair = {game.home_team_id, game.away_team_id}
    query = select(Game).where(
        Game.sport == game.sport,
        Game.home_team_id.in_(pair),
        Game.away_team_id.in_(pair),
        Game.game_id != game.game_id,
        Game.home_score.is_not(None),
        Game.away_score.is_not(None),
    )
    if game.kickoff_time is not None:
        query = query.where(Game.kickoff_time < game.kickoff_time)
    else:
        query = query.where(Game.game_date < game.game_date)
    prior = db.scalars(query.order_by(Game.game_date.desc()).limit(1)).first()
    if prior is None:
        return None
    hs, as_ = prior.home_score, prior.away_score
    event = _event_text(prior.event_name)
    if prior.season_type == SEASON_POSTSEASON and prior.sport == SPORT_NFL:
        when = f"in the {prior.season} NFL postseason"
    elif prior.season_type == SEASON_POSTSEASON:
        name = _bowl_part(prior.event_name) or event
        when = f"in the {prior.season} {name}" if name else f"in the {prior.season} postseason"
    elif prior.round == "conf_championship" and _place(prior.home_team.conference, 40):
        conference = _without_scores(_place(prior.home_team.conference, 40))
        when = f"in the {prior.season} {conference} Championship"
    else:
        when = f"in Week {prior.week} of {prior.season}"
    if hs == as_:
        return f"tied {hs}-{as_} {when}"
    winner = _short_name(prior.home_team if hs > as_ else prior.away_team)
    return f"{winner} won {max(hs, as_)}-{min(hs, as_)} {when}"


def _weather(db: Session, game: Game) -> str | None:
    if game.stadium is not None and game.stadium.is_dome:
        return "indoors"
    w = db.get(Weather, game.game_id)
    if w is None or w.temp_f is None:
        return None
    if game.kickoff_time is not None and _utc(w.captured_at) >= _utc(game.kickoff_time):
        return None
    text = f"{w.temp_f:.0f} degrees"
    if w.wind_mph is not None:
        text += f", wind {w.wind_mph:.0f} mph"
    return text + ", rain or snow likely" if w.precipitation else text


def _factor_lines(
    factors: list[dict], home: TeamFacts, away: TeamFacts, sport: str, spread_home: float | None
) -> tuple[str, ...]:
    phrases = FACTOR_PHRASES | (CFB_PHRASE_OVERRIDES if sport == SPORT_CFB else {})
    fewest_games = min(home.games_this_season, away.games_this_season)
    lines, market_done = [], False
    for f in factors:
        feature = f.get("feature")
        if feature in MARKET_FEATURES:
            if market_done or not spread_home:
                continue
            market_done = True
            favorite = home if spread_home > 0 else away
            lines.append(f"{favorite.name}: betting market")
            continue
        team = home if f["direction"] == "home" else away
        phrase = phrases.get(feature)
        if phrase is None:
            continue
        if fewest_games < FORM_WINDOWS.get(feature, 0):
            phrase += " (this window still includes last season's games)"
        lines.append(f"{team.name}: {phrase}")
    return tuple(lines)


def _total(db: Session, game: Game) -> float | None:
    odds = latest_odds_by_game(db, {game.game_id: game}).get(game.game_id)
    if odds is not None and odds.total is not None:
        return odds.total
    return game.total_line


def build_game_facts(
    db: Session,
    game: Game,
    home_win_prob: float,
    factors: list[dict],
    spread_home: float | None,
    ranks: dict[int, int] | None = None,
    prev_ranks: dict[int, int] | None = None,
    market_home_prob: float | None = None,
) -> GameFacts:
    ranks, prev_ranks = ranks or {}, prev_ranks or {}
    home = _team_facts(db, game, game.home_team, ranks, prev_ranks)
    away = _team_facts(db, game, game.away_team, ranks, prev_ranks)
    return GameFacts(
        sport=game.sport,
        home=home,
        away=away,
        home_win_prob=home_win_prob,
        spread_home=spread_home,
        total=_total(db, game) if spread_home is not None else None,
        when=_when(game),
        venue=_venue(game),
        is_neutral_site=bool(game.is_neutral_site),
        matchup_note=_matchup_note(game),
        occasion=_occasion(game),
        stakes=_stakes(game),
        last_meeting=_last_meeting(db, game),
        weather=_weather(db, game),
        factor_lines=_factor_lines(factors, home, away, game.sport, spread_home),
        poll_available=bool(ranks),
        market_home_prob=market_home_prob if spread_home is not None else None,
    )


def model_picks_home(home_win_prob: float) -> bool:
    """The model always has a pick: the side the stored probability favors,
    the home team on an exact 0.5."""
    return home_win_prob >= 0.5


def model_pick(facts: GameFacts) -> TeamFacts:
    return facts.home if model_picks_home(facts.home_win_prob) else facts.away


def higher_seed(facts: GameFacts) -> TeamFacts | None:
    """The team with the better (smaller) seed, or None without two different seeds."""
    home, away = facts.home.seed, facts.away.seed
    if not home or not away or home == away:
        return None
    return facts.home if home < away else facts.away


def is_near_even(facts: GameFacts) -> bool:
    """The home percentage rounds to 49, 50 or 51. These games are narrated
    from the template, which always names the pick."""
    return abs(round(facts.home_win_prob * 100) - 50) <= 1


def market_favorite(facts: GameFacts) -> tuple[TeamFacts, TeamFacts] | None:
    if facts.spread_home is None or facts.spread_home == 0:
        return None
    if facts.spread_home > 0:
        return facts.home, facts.away
    return facts.away, facts.home


# Points between the model's and the market's probability for the model's pick.
# Under SAME the two read as level; STRONG or more earns "well ahead" wording.
COMPARISON_SAME_PTS = 3.0
COMPARISON_STRONG_PTS = 8.0


def market_gap_points(facts: GameFacts) -> float | None:
    """The model's probability for its pick minus the market's, in points.
    None when no line is narrated. Without a moneyline the spread stands in."""
    if facts.spread_home is None:
        return None
    market = facts.market_home_prob
    spread_says_home = facts.spread_home > 0
    # A moneyline whose favorite disagrees with the narrated spread is not used.
    if market is None or (
        facts.spread_home != 0 and market != 0.5 and (market > 0.5) != spread_says_home
    ):
        market = market_prob_from(None, None, facts.spread_home)
    pick_is_home = model_picks_home(facts.home_win_prob)
    model_p = facts.home_win_prob if pick_is_home else 1 - facts.home_win_prob
    market_p = market if pick_is_home else 1 - market
    return 100 * (model_p - market_p)


def model_vs_market(facts: GameFacts) -> str | None:
    """How the model's confidence in its pick compares with the market's:
    "split", "more", "less" or "same". None when no line is narrated."""
    gap = market_gap_points(facts)
    if gap is None:
        return None
    pair = market_favorite(facts)
    if pair is not None and pair[0] is not model_pick(facts):
        return "split"
    if abs(gap) < COMPARISON_SAME_PTS:
        return "same"
    return "more" if gap > 0 else "less"


def _comparison_line(facts: GameFacts) -> str | None:
    relation = model_vs_market(facts)
    if relation is None:
        return None
    pick = model_pick(facts).name
    # NFL short names are nicknames: "the Steelers".
    if facts.sport == SPORT_NFL:
        pick = f"the {pick}"
    gap = market_gap_points(facts) or 0.0
    much = "much " if abs(gap) >= COMPARISON_STRONG_PTS else ""
    text = {
        "split": "the model and the market pick different teams",
        "more": f"the model is {much}more confident in {pick} than the market",
        "less": f"the model is {much}less confident in {pick} than the market",
        "same": f"the model is about as confident in {pick} as the market",
    }[relation]
    return f"Model vs market: {text}."


def _market_line(facts: GameFacts) -> str:
    if facts.spread_home is None:
        return "No betting line posted for this game."
    total = f" Total {facts.total:g}." if facts.total is not None else ""
    pair = market_favorite(facts)
    if pair is None:
        return f"Betting market: a pick'em.{total}"
    fav, dog = pair
    line = abs(facts.spread_home)
    return (
        f"Betting market: {fav.name} favored by {line:g} points "
        f"({fav.abbr} -{line:g}, {dog.abbr} +{line:g}).{total}"
    )


def _team_block(t: TeamFacts, sport: str, poll_available: bool, trusted: bool) -> list[str]:
    if trusted:
        head = f"{t.name} ({t.abbr})"
    else:
        head = f"{t.full_name} ({t.abbr})" + (
            f", also called the {t.mascot}" if t.mascot else ""
        )
    rows = [head, f"- Record this season: {t.record}"]
    if t.postseason_record:
        rows.append(f"- Postseason: {t.postseason_record} in the postseason")
    if t.seed:
        rows.append(f"- Seed: No. {t.seed}")
    if t.rank:
        rows.append(f"- AP rank: #{t.rank}" + (f", {t.rank_note}" if t.rank_note else ""))
    elif sport == SPORT_CFB and poll_available:
        rows.append("- AP rank: unranked")
    for label, value in (
        ("Last game", t.last_game), ("Streak", t.streak),
        ("Scoring", t.scoring), ("Rest", t.rest),
    ):
        if value:
            rows.append(f"- {label}: {value}")
    if t.games_this_season == 0:
        rows.append("- First game of the season")
    if not trusted:
        rows += [f"- Injury report: {injury}" for injury in t.injuries]
    return rows


def _sheet_lines(facts: GameFacts, trusted: bool) -> list[str]:
    model_fav = model_pick(facts)
    model_dog = facts.away if model_fav is facts.home else facts.home
    p = facts.home_win_prob if model_fav is facts.home else 1 - facts.home_win_prob
    hair = ", by a hair (both round to 50%)" if f"{p:.0%}" == f"{1 - p:.0%}" else ""
    lines = [
        f"Sport: {facts.sport}",
        f"Matchup: {facts.away.name} at {facts.home.name}"
        + (" (neutral site)" if facts.is_neutral_site else ""),
        f"When: {facts.when}",
    ]
    if facts.venue and not trusted:
        lines.append(f"Where: {facts.venue}")
    note = _without_scores(facts.matchup_note) if trusted else facts.matchup_note
    if note:
        lines.append(f"Game type: {note}")
    if facts.occasion and facts.occasion != facts.matchup_note:
        lines.append(f"Occasion: {facts.occasion}")
    if facts.stakes:
        lines.append(f"Stakes: {facts.stakes}")
    higher = higher_seed(facts)
    if higher:
        lines.append(f"Higher seed: {higher.name}")
    lines.append(
        f"Model: {model_fav.name} {p:.0%} to win, {model_dog.name} {1 - p:.0%}"
    )
    lines.append(f"Model's pick: {model_fav.name}{hair}")
    lines.append(_market_line(facts))
    comparison = _comparison_line(facts)
    if comparison:
        lines.append(comparison)
    if facts.last_meeting:
        lines.append(f"Last meeting: {facts.last_meeting}")
    if facts.weather:
        lines.append(f"Weather: {facts.weather}")
    lines.append("")
    lines += _team_block(facts.home, facts.sport, facts.poll_available, trusted)
    lines.append("")
    lines += _team_block(facts.away, facts.sport, facts.poll_available, trusted)
    if facts.factor_lines:
        lines += ["", "Biggest factors behind the model's number (team they favor: factor):"]
        lines += [f"- {line}" for line in facts.factor_lines]
    return lines


def render_fact_sheet(facts: GameFacts) -> str:
    return "\n".join(_sheet_lines(facts, trusted=False))


def trusted_numbers_text(facts: GameFacts) -> str:
    """The sheet without per-game feed text: no venue, injury report or mascot,
    and no score or streak inside the game type. Scores, records, streaks and
    ranks in the narration are checked against this, so a number smuggled into
    a venue, player, mascot or conference string backs no claim."""
    return "\n".join(_sheet_lines(facts, trusted=True))
