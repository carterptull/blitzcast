# Blitzcast

An AI/ML-powered NFL matchup predictor by Paymon Software: pick a 2026
matchup, get a win probability plus a natural-language explanation. See
[DECISIONS.md](./DECISIONS.md) for the rationale behind key technical
choices.

## Architecture

- **`frontend/`** — Next.js 16 + TypeScript + Tailwind v4 (App Router,
  `src/`). Routes: `/` (redirects to `/nfl`), `/[sport]` (slate for
  `nfl`/`cfb`: `?week=N` for a regular week, `?round=<slug>` for a
  postseason round), `/[sport]/matchup/[gameId]`, `/how-it-works`. Typed API
  client in `src/lib/api.ts`; contract types in `src/lib/types.ts`; mock
  fixtures in `src/lib/mock.ts` and `src/lib/mockCfb.ts`
  (`NEXT_PUBLIC_USE_MOCK=1`).
- **`backend/app/`** — FastAPI. Contract endpoints: `/api/teams`,
  `/api/schedule`, `/api/slates`, `/api/games` (optional `round` slug),
  `/api/predictions/{game_id}`. `app/postseason.py` is the single home for
  round rules (game types, rounds, slugs, labels, event names). Predictions
  are **cached rows** written by `app/jobs/predict_week.py` — never computed
  per-request. Narration: `app/services/fact_sheet.py` (pre-game facts),
  `narrate.py` (Claude plus the `check_narration` guardrail), and
  `fallback_narration.py` (deterministic template).
- **`backend/ml/`** — Elo (`elo.py`), leakage-safe features
  (`features.py`), XGBoost + Platt calibration (`train.py`), walk-forward
  backtest vs Vegas (`backtest.py`), SHAP (`explain.py`). `ml/artifacts/` is
  gitignored except `latest.json` and the current model per sport
  (`model_1.0.0.joblib`, `cfb/model_cfb-1.0.0.joblib`), committed on purpose
  (see DECISIONS.md).
- **`backend/data_pipeline/`** — idempotent upsert loaders: seeds,
  historical backfill (nflverse via `nflreadpy`), weekly refreshes (odds,
  weather, injuries, CFB team-game stats), `refresh_week.py` orchestrator. All external team
  names route through `team_names.py`.
- **Postgres 16** via `docker/docker-compose.yml`; schema managed by
  Alembic (`backend/alembic/`).
- **`diagrams/`** — hand-maintained Mermaid architecture diagrams (start at
  `diagrams/overview.md`). When a change alters something one of them shows
  (schema, a pipeline step or cron schedule, a narration guardrail, the
  prediction read path, ML training windows, security headers), update that
  diagram and its footer stamp in the same PR. The re-check table and
  GitHub Mermaid syntax rules are in `diagrams/README.md`.

## Commands

Backend (from `backend/`, using `.venv\Scripts\python`):
- API: `python -m uvicorn app.main:app --reload` (port 8000)
- Tests: `python -m pytest` · Lint: `python -m ruff check .`
- Migrations: `python -m alembic upgrade head`
- Pipeline: `python -m data_pipeline.seed` / `.backfill` /
  `.refresh_week`; model: `python -m ml.train` / `ml.backtest`;
  predictions: `python -m app.jobs.predict_week` (default week plus any
  game kicking off within 7 days plus every published postseason game;
  Claude narrates only inside the 7 days; exits 1 on a failed game or a
  coverage gap); coverage check: `python -m app.jobs.coverage --sport nfl|cfb`;
  narration quality:
  `python -m app.jobs.narration_eval --sport nfl --week N --stored`

Frontend (from `frontend/`): `npm run dev` / `lint` / `build` (port 3000)

Full setup + env vars: [README.md](./README.md) and
[backend/README.md](./backend/README.md).

## Conventions & constraints

- **Branding:** public-facing identity is "Paymon" / "Paymon Software"
  only. Never put the maintainer's real name in code, comments, or docs.
  The one functional exception is the portfolio origin inside
  `frontend/next.config.ts`'s `frame-ancestors` CSP value, which has to name
  the embedding domain; everywhere else, call it "the maintainer's
  portfolio site".
- **User-visible copy:** no em dashes or en dashes anywhere a visitor can
  see (UI text, narration, `security.txt`). Check both the literal
  characters and the `&mdash;`/`&ndash;` entities: a past bug shipped
  through the entity form after a literal-character grep missed it.
- **Version:** SemVer, single source of truth is `frontend/package.json`'s
  `version` field (displayed in the footer); releases are tagged on GitHub.
  `MODEL_VERSION` (`1.0.0`; `MODEL_VERSION_CFB` `cfb-1.0.0`) is separate —
  it stamps ML artifacts and prediction rows, not the app release.
  `security.txt`'s `Expires` date needs renewing before 2027-09-14.
- **Leakage rule (ML):** every feature for game G uses only data from
  strictly before G's kickoff. Tests enforce this — keep it that way.
- **Completion invariant:** never key "is this game over" off the
  `Game.status` column. It's derived, unindexed, and has been wrong before
  (set final on the home score alone). Always check
  `home_score is not None and away_score is not None` directly, at every
  call site (status filter, verdict grading, the season record, the
  feature builder's played-game checks, the stats refresh, and the NFL
  loader's status).
- **LLM boundary:** Claude narrates model output only; it never predicts,
  never alters probabilities, and the booth always names the model's pick
  (the side the stored probability favors; never toss-up or coin-flip
  wording for the model's view; a near-even game, `is_near_even`, skips
  Claude and the kept step and gets the template). It writes from the
  fact sheet built in `fact_sheet.py` (pre-kickoff data only; every feed string is cleaned by
  `_clean()`, and the prompt marks the sheet as data, never instructions),
  and every draft must pass `check_narration` in `narrate.py` (no links,
  handles or digit runs, percentages and team attribution, market
  favorite and line wording, model-vs-market comparison wording against
  the sheet's "Model vs market" line, names, scores, records, ranks,
  seeds and higher/lower seed wording, past bowl results, no game result
  on a bye, and no percentage said of the market). A
  checkable fact (which team is actually favored) must never be misstated
  even if the cited number is correct. If no draft passes, `predict_week`
  keeps the stored narration only if it is still exactly true today
  (`still_true`: exact percentages, every other number on today's sheet),
  else uses the deterministic template in `fallback_narration.py`, else a
  minimal model-only line if even the fact sheet cannot be built. After 3
  consecutive Claude API failures or an auth error, the run stops
  calling Claude and prints one extra line. The run ends with
  `narration: N written, K kept, F fallback, L minimal, J none`.
- **Market-factor SHAP direction:** in `ml/explain.py`, `market_spread_home`
  and `market_home_prob`'s displayed `direction` comes from the feature's
  own raw value, never the SHAP sign — these represent an independently
  checkable fact (which team the market favors), and a tree ensemble's
  local SHAP attribution can legitimately point the other way near a
  toss-up line. Every other feature still uses SHAP sign; only add a
  feature to `_MARKET_GROUND_TRUTH` if it has a similar independent truth
  to check against.
- **Neutral-site games:** `Game.venue_name`/`is_neutral_site` hold the raw
  nflverse or CFBD venue for neutral-site games. A neutral NFL game links
  `stadium_id` when the venue name matches a known stadium (so the Super
  Bowl at SoFi gets dome weather); one with no match keeps `stadium_id`
  NULL, and `refresh_weather.py` fetches it by venue-name geocoding
  instead of lat/lon. Don't reintroduce a bare `stadium is None: skip`
  check without also checking `venue_name`.
- **Postseason identity** comes from `Game.season_type` / `Game.round`,
  never from week arithmetic. CFB postseason games live at slate week 17
  (`CFB_POSTSEASON_WEEK`), and `app/postseason.py` is the only place that
  maps rounds.
- **CFBD postseason rankings are never loaded:** the final poll, published
  after the title game, is filed as postseason week 1. Postseason games
  read the latest regular-season poll.
- **Postseason spec:** `docs/superpowers/specs/2026-11-19-postseason-design.md`;
  its requirement IDs are enforced by `backend/tests/test_spec_traceability.py`
  (a test proving a requirement cites its ID).
- **Game ids:** one rule on both sides, `^[A-Za-z0-9_-]{1,32}$`
  (backend `Path` in the predictions router, frontend `isGameId` in
  `api.ts`). Change them together.
- **API docs:** `/docs`, `/redoc` and `/openapi.json` are off unless
  `API_DOCS=1` (set in `backend/.env` for local use).
- **Season defaults** come from `app/season.py`'s `current_season`,
  never a hard-coded year as a batch job's `--season` default.
- **Model artifacts:** `latest.json` carries a `sha256` that
  `load_latest` verifies, so a retrain must write it (`train.py` does,
  via `write_latest`).
- **API keys** live in gitignored `.env` files (examples checked in). All
  jobs degrade gracefully when keys are missing — preserve that property.
- **Odds API budget:** free tier, 500 req/month — odds are fetched by the
  daily/weekly batch only, never per user request.
- **Moneyline sanity:** `app/market.py` (`real_moneyline`,
  `plausible_moneylines`) is the single rule for ingest, features, and the
  API; don't add a second one.
- **Comments:** minimal, clean, simple.
- Python: SQLAlchemy 2.x typed `Mapped` style, ruff-clean. Schema changes
  go through Alembic migrations, never manual edits.
- **Python dependencies are pinned** (`==`) in `backend/requirements.txt`
  and `requirements-dev.txt`. The committed `.joblib` models were saved
  under the pinned xgboost/scikit-learn, so bump those only together with a
  retrain and a re-commit of the artifacts. Production Python is pinned
  to `3.13` by `backend/.python-version`, which all three Railway services
  build from; change it together with CI's `python-version`.
- **npm `overrides`** in `frontend/package.json` patch transitive
  advisories. Scope a major-version override to the packages that consume
  it (`glob` 14 and `minimatch` 11 for jest and typescript-estree, `parse5` 8 for jsdom), never
  eslint's own `minimatch` 3, and drop an entry once its parent asks for
  the patched version itself. Check with `npm audit` and
  `npm audit --omit=dev` as well as Dependabot.
- **Adding an API field:** this repo has shipped three separate
  contract-drift bugs from `frontend/src/lib/types.ts` disagreeing with
  `backend/app/schemas.py` on nullability or enum values. A new field
  touches all five of these, in the same change: `backend/app/schemas.py`;
  the builder in `backend/app/services/predictions.py`; the mock path in
  `backend/app/mock_data.py`; `frontend/src/lib/types.ts` (match
  nullability exactly); and `frontend/src/lib/mock.ts` /
  `frontend/src/lib/mockCfb.ts`. Assert it in
  `frontend/src/lib/__tests__/api.test.ts`.
- **Issue reporting:** security reports go through GitHub private
  vulnerability reporting (`SECURITY.md`, `security.txt`). GitHub's issue
  chooser lists it on its own because the repo has a security policy, so
  `.github/ISSUE_TEMPLATE/config.yml` only turns blank issues off and
  defines no contact link (a second one would show a duplicate entry). The
  footer's Report an Issue link opens the issue chooser in a new tab,
  because the site is embedded in the maintainer's portfolio site and
  GitHub refuses framing.
- **Icons are generated:** `favicon.ico`, `icon.svg` and `apple-icon.png`
  in `frontend/src/app/` are outputs of `npm run icons`. Edit
  `frontend/scripts/icons/*.svg`, run it (needs `npm ci`), and commit the
  outputs. Keep `frontend/src/components/BrandMark.tsx` in sync with
  `ball-32.svg`; `brand-assets.test.ts` pins the files and palette.
