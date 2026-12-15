# Blitzcast Backend

Python/FastAPI service that owns the data pipeline, the win-probability
model, and the prediction API. Built by Paymon Software.

How the pieces fit together is drawn in [`../diagrams/`](../diagrams/README.md):
the [daily refresh](../diagrams/daily-refresh-sequence.md), the
[prediction read path](../diagrams/prediction-request-sequence.md), the
[narration guardrails](../diagrams/llm-narration-boundary.md), the
[ML pipeline](../diagrams/ml-pipeline.md), and the [schema](../diagrams/er-diagram.md).

## Setup

Requires Python 3.13 (production pins it in `.python-version`) and Docker Desktop (for
Postgres).

```powershell
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
copy .env.example .env   # then paste real API keys into .env
```

Dependencies are pinned to the versions production runs. Don't bump
xgboost or scikit-learn without retraining; see `CLAUDE.md`.

Start Postgres (from the repo root):

```powershell
docker compose -f docker/docker-compose.yml up -d
```

All commands below run from `backend/` with the venv's Python
(`.venv\Scripts\python` on Windows, `.venv/bin/python` elsewhere).

## Environment variables (`backend/.env`)

| Var | Purpose |
|---|---|
| `DATABASE_URL` | Postgres connection (default matches docker-compose) |
| `ODDS_API_KEY` | The Odds API (odds refresh) |
| `CFBD_API_KEY` | CollegeFootballData API (all CFB seed/backfill/refresh jobs) |
| `VISUAL_CROSSING_API_KEY` | Visual Crossing weather (weather refresh) |
| `ANTHROPIC_API_KEY` | Claude API (prediction narration) |
| `ANTHROPIC_MODEL` | Narration model (default `claude-haiku-4-5-20251001`) |
| `CORS_ORIGINS` | Allowed frontend origins (default `http://localhost:3000`) |
| `API_DOCS` | `1` serves `/docs`, `/redoc` and `/openapi.json` (off by default; `.env.example` sets it for local use) |
| `BLITZCAST_MOCK` | `1` serves fixture predictions (no DB/model needed) |
| `MODEL_VERSION` | Version stamped on NFL artifacts and prediction rows (default `1.0.0`) |
| `MODEL_VERSION_CFB` | Same stamp for CFB (default `cfb-1.0.0`) |

Every job degrades gracefully when its key is missing: odds/weather/injury
refreshes print a message and exit; narration skips the AI draft and uses the
deterministic template.

## Commands

| Task | Command |
|---|---|
| Apply migrations | `python -m alembic upgrade head` |
| New migration | `python -m alembic revision --autogenerate -m "msg"` |
| Seed teams/stadiums (NFL) | `python -m data_pipeline.seed` |
| Historical backfill (NFL, 2021-2026) | `python -m data_pipeline.backfill` |
| Sync 2026 schedule (NFL) | `python -m data_pipeline.refresh_schedule` |
| Refresh team game stats (NFL) | `python -m data_pipeline.refresh_stats [--season 2026]` |
| Refresh odds (NFL) | `python -m data_pipeline.refresh_odds` |
| Refresh weather (NFL) | `python -m data_pipeline.refresh_weather [--sport nfl\|cfb] [--backfill-days N]` |
| Refresh injuries (NFL) | `python -m data_pipeline.refresh_injuries` |
| Full weekly refresh + predict (NFL) | `python -m data_pipeline.refresh_week` |
| Seed teams/conferences (CFB) | `python -m data_pipeline.seed_cfb` |
| Historical backfill (CFB, 2021-2026) | `python -m data_pipeline.backfill_cfb` |
| Sync current-season schedule (CFB) | `python -m data_pipeline.refresh_schedule_cfb [--season 2026]` |
| Refresh team game stats (CFB) | `python -m data_pipeline.refresh_stats_cfb [--season 2026]` |
| Refresh AP/Coaches polls (CFB) | `python -m data_pipeline.refresh_polls_cfb` |
| Full weekly refresh + predict (CFB) | `python -m data_pipeline.refresh_week_cfb` |
| Persist Elo snapshots | `python -m ml.compute_ratings --sport nfl\|cfb` |
| Train model | `python -m ml.train --sport nfl\|cfb` |
| Backtest (writes `ml/reports/`) | `python -m ml.backtest --sport nfl\|cfb` |
| Predict the default week plus the next 7 days | `python -m app.jobs.predict_week --season 2026 --sport nfl\|cfb` |
| Predict one week only | `python -m app.jobs.predict_week --season 2026 --week 1 --sport nfl\|cfb` |
| Coverage check (read-only; exits 1 on a gap) | `python -m app.jobs.coverage --sport nfl\|cfb [--season 2026]` |
| Check narration quality | `python -m app.jobs.narration_eval --sport nfl\|cfb --week N [--season 2026] [--limit 20] --stored` |
| Backfill walk-forward predictions | `python -m app.jobs.backfill_predictions --sport nfl\|cfb` |
| Run API | `python -m uvicorn app.main:app --reload` |
| Tests | `python -m pytest` |
| Lint | `python -m ruff check .` |

`--sport` defaults to `nfl` on every ML/prediction command, including
`refresh_weather`. `--season` defaults to the current season from
`app/season.py` (`current_season`: NFL rolls over in March, CFB in
June), so the 2026 in the examples above is only an override. CFB has
no injury refresh (no standardized CFB injury report exists):
`refresh_schedule_cfb`, `refresh_stats_cfb`, `refresh_odds --sport cfb`,
`refresh_weather --sport cfb`, and `refresh_polls_cfb` are the in-season
CFB syncs, bundled by `refresh_week_cfb`. CFB games get real stadium
coordinates from CFBD (unlike NFL's Team-derived `stadium_id`), so
weather works there too, checked against the Visual Crossing free tier's
1000 records/day. It's currently display-only for CFB, though: the
trained CFB model saw zero-variance weather in every historical row (it
was never populated before), so its trees have no split on it, and this
can't change any existing model's predictions until a future retrain.

`refresh_stats` re-ingests play-by-play into `team_game_stats`, which feeds
the rolling EPA and turnover form features. It runs inside `refresh_week`
and skips cleanly until the season's first game is final.
`refresh_stats_cfb` does the same for CFB from CFBD team-game PPA (one call a
day, turnovers and yards stay NULL) and runs inside `refresh_week_cfb`.

`backfill_predictions` reconstructs a season-record's worth of history for
the "Called it"/"Missed" UI and the `/api/record` endpoint: it walk-forward
retrains a model per holdout season (2023-2025) that has never seen that
season, scores it, and writes the result under a distinct
`backtest-1.0.0` / `backtest-cfb-1.0.0` model version, mirroring
`ml/backtest.py`. The shipped model artifact is never used for this,
since it trained on 2022-2024 and calibrated on 2025, so its accuracy on
them would be in-sample.
Rows written this way are excluded from `/api/record` and from the slate's
prediction probability, and are labeled "Reconstructed from a backtest,
not a live call made before kickoff" on the matchup page. Its own ad-hoc
verification snippet (used during development, not part of the committed
report) does not filter CFB to FBS-vs-FBS the way `ml/backtest.py`'s
report does, so re-running it will read a higher CFB accuracy than the
report's number unless filtered manually.

First-time bootstrap order per sport: migrate (once) → seed → backfill →
compute_ratings → train → backtest → predict_week → run API.
(`compute_ratings` persists Elo snapshots to `team_ratings` for inspection
and analysis; the serving path does not read that table, since
`ml/features.py` replays Elo itself when building features.) NFL and CFB
pipelines are independent. Run either or both in any order after
migrations.

## API

- `GET /health`
- `GET /api/teams`
- `GET /api/schedule?season=2026`
- `GET /api/slates?season=2026`: every regular week and postseason round
  (NFL Wild Card to Super Bowl; CFB bowls and each CFP round, all stored at
  week 17) with labels, game count and kickoff span; cached 60 seconds
- `GET /api/games?week=1&season=2026` (optional `round=<slug>`, e.g.
  `week=17&round=bowls`; an unknown slug is a 422)
- `GET /api/predictions/{game_id}` (404 unknown game; `prediction_status:
  "pending"` when a game exists but has no prediction yet)
- `GET /api/record?sport=NFL|CFB&season=2026`: current-season accuracy
  (`correct`/`total`) alongside the market's accuracy over the identical
  graded sample (`market_correct`/`total`). A game is graded only when it
  has a final score, a non-tie result, a model probability that isn't an
  exact 0.5 pick'em, and a market probability that clears the same bar;
  reconstructed (`backtest*`) predictions never count. `sufficient` is
  `false` below 10 graded games. Omitting `sport` combines both.

`/api/teams`, `/api/schedule`, `/api/slates`, and `/api/games` take an optional
`sport=NFL|CFB` query param (case-insensitive, default `NFL`; unknown values
422). `/api/predictions/{game_id}` needs no sport: game ids are globally
unique (CFB ids are prefixed `cfb_`) and the response carries `sport`.
`predict_week` takes `--sport nfl|cfb` (default `nfl`).

Without `--week`, `predict_week` predicts the default week plus every
unplayed game kicking off within `LOOKAHEAD_DAYS` (7, a constant in
`app/jobs/predict_week.py`, not a flag). One failing game is rolled back and
the slate continues. The run prints `predictions: N ok, F failed`, then a
coverage line, and exits 1 if any game failed or any selected game has no
prediction or no booth section. `python -m app.jobs.coverage` runs that same
coverage check alone and read-only. A dead-even probability is stored as
0.5001 or 0.4999, toward the spread favorite, else the moneyline favorite,
else home.

`narration_eval` only reads the database. `--stored` re-checks each game's
saved narration against today's guardrail (free, no API calls). Without it,
fresh narrations are generated, which **spends Anthropic tokens** (up to 3
calls per game) and refuses to run unless you also pass `--spend-tokens`.
Every mode also verifies the deterministic fallback passes the guardrail and
exits 1 if it does not. Each `predict_week` run ends with
`narration: N written, K kept, F fallback, L minimal, J none` (preceded by
`narration: near-even games written from the template by design: N` when
nonzero) and a `WARNING:` line when any game has no narration.

`/api/games` and `/api/schedule` also take `status=all|final|upcoming`
(default `all`), filtering on whether both scores are present, not on the
`Game.status` column. Unlike `sport`, an unrecognized `status` value falls
back to `all` silently rather than 422ing.

`game_id` must match `^[A-Za-z0-9_-]{1,32}$`, `season` is 2000 to 2100 and
`week` is 0 to 30; anything else is a 422. `/api/schedule`, `/api/slates`
and `/api/record` are cached in-process for 60 seconds. CORS allows `GET` only,
without credentials.

Interactive docs at `http://localhost:8000/docs` need `API_DOCS=1` in
`backend/.env` first (they are off by default, along with `/redoc` and
`/openapi.json`). Set `BLITZCAST_MOCK=1` to serve fixture data so the
frontend can develop without a database.

## Data sources & free-tier discipline

- **nflverse** (via `nflreadpy`): schedules incl. 2026, play-by-play EPA,
  injuries, historical closing lines. No key needed. Historical
  `spread_line`/moneylines from nflverse are the *training* market feature.
  For a week nflverse hasn't scheduled real broadcast times for yet
  (observed for Week 18 seasons far in advance), it fills every game's
  `gametime` with one repeated placeholder string rather than leaving it
  blank; `games_loader.py` detects that pattern and writes `kickoff_time`
  as `NULL` (shown as TBD) for the whole week instead of a fake confident
  time. CFB already handled this correctly via CFBD's explicit TBD flag.
- **The Odds API** (`ODDS_API_KEY`): current 2026 odds only. Free tier is
  500 requests/month; one call returns all games, so run
  `refresh_odds` **at most once per day** (~30 calls/month). Never call it
  per user request. The app always reads cached odds from Postgres.
- **CollegeFootballData** (`CFBD_API_KEY`): the single source for CFB.
  Teams, venues, games, betting lines, team-game PPA, and AP/Coaches
  polls. Every CFB job exits early when the key is missing.
- **Visual Crossing** (`VISUAL_CROSSING_API_KEY`): kickoff forecasts for
  upcoming outdoor games (both NFL and CFB); domes are skipped. Neutral-
  site/international games are looked up by venue name (geocoded by
  Visual Crossing) rather than lat/lon, since most have no `Stadium` row.
  A daily 8-day-ahead CFB slate is checked against the free tier's 1000
  records/day and stays comfortably under it alongside NFL's own run.
- **Claude API** (`ANTHROPIC_API_KEY`): narrates the model output only,
  never computes the prediction. It writes from a pre-game fact sheet
  (records, last result, streak, venue, the betting line in words, NFL
  injury-report names, CFB poll ranks) and every draft is checked against
  that sheet before it is stored. Feed text (team, venue and player names)
  is cleaned to one plain line before it reaches the sheet, the sheet is
  marked as data in the prompt, and the copy may not contain links, handles
  or long digit runs. If no draft passes, the stored narration is kept only
  when it is still exactly true today (`still_true`), else a deterministic
  template is used, else a minimal model-only line when even the fact sheet
  cannot be built. The booth always names the model's pick, and a draft or
  stored text that calls it a toss-up or coin flip is rejected. A near-even
  game (the home percentage rounds to 49, 50 or 51) makes no API call and
  gets the template. Comparisons with the market ("more confident than the
  market") must match the sheet's "Model vs market" line, which is built
  from the market's own probability.

## Model

XGBoost (shallow, regularized) + Platt calibration on a time-aware holdout.
Features are leakage-safe home-minus-away diffs (Elo, rolling EPA/form,
rest, injuries incl. QB status, weather, market). Walk-forward backtest
results live in [`ml/reports/backtest.md`](ml/reports/backtest.md).
`ml/artifacts/` is gitignored except `latest.json` and the current model per
sport, which are committed so a deploy serves exactly the model the
published numbers describe (see `DECISIONS.md`). A retrain
(`python -m ml.train`) produces new weights and needs a re-commit.

`ml/train.py` asserts the training and calibration windows are temporally
disjoint (`assert_temporally_disjoint`, raises if the latest training
kickoff is not strictly before the earliest calibration kickoff) before
fitting. There's no plan to retrain mid-season today: Elo and the rolling
form features already adapt within a season without a retrain, and
widening `TRAIN_SEASONS` mid-season would need its own validated
methodology first. The guard exists so that whenever that happens, a
window overlap fails loudly instead of quietly leaking into the model.
