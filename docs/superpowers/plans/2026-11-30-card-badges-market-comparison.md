# v1.3.1 Card Badges and Market Comparison Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop event badges from truncating on game cards. Stop the booth from misstating how the model's confidence compares with the market's.

**Architecture:**
- **Card:** the event name moves to its own full-width line above the time row, and the time and badges can no longer shrink.
- **Booth:** the fact sheet gains a "Model vs market" line, computed from the same de-vigged market probability the site shows ("Model 74% · Market 74%"). A new `check_narration` rule rejects comparison wording ("more confident than", "ahead of", "in line with", "well ahead") that contradicts that line. Stored narrations are re-checked through `still_true`, so the bad SEC text gets replaced on the next cron after deploy.

**Tech Stack:** Next.js 16 + Tailwind v4 + Jest (frontend); FastAPI services + pytest (backend).

**Spec:** this plan. Findings from the 2026-11-30 manual check (memory note blitzcast-postseason-followups). Parent design: `docs/superpowers/specs/2026-11-19-postseason-design.md` (PS-F7/PS-V3 event badge).

## Global Constraints

- No em or en dashes in visitor-visible text, as characters or entities.
- No API contract change, no migration, `MODEL_VERSION` unchanged, no retrain.
- The LLM boundary holds: Claude never sees or cites the market's percentage, and the new sheet line carries no digits.
- App version 1.3.1 (`frontend/package.json`), with a CHANGELOG `[1.3.1]` section, a DECISIONS entry, CLAUDE.md (LLM boundary bullet) and diagram footers for any diagram whose content changes.
- Git and GitHub: authored and committed under the maintainer's own git identity only, with no attribution lines of any kind. Branch `ct/fix/card-badges-market-comparison`, PR via `--body-file`, merge outside 09:00 to 10:00 UTC, release `v1.3.1`.

## Review Focus

1. **The comparison points at the model** ("the market is more bullish than the model"): the direction inverts. Tested in Task 2.
2. **No market probability on the sheet** (no posted line): the existing no-line market rule still rejects market talk, and the comparison rule cannot crash on None. Tested in Task 2.
3. **The model and the market pick different teams:** "less confident than the market" fails, and "more confident" is true. Tested in Task 2.
4. **Agreement words about the pick side** ("The betting market agrees, with Utah favored"), as the template writes them: these must still pass. They are not gap claims. Tested in Task 2.
5. **A long event name plus Prime Time plus "Called it" at narrow card width:** nothing wraps mid-word, and the badge shows its full name in a `title` tooltip. Tested in Task 1 and checked in Chrome at 375px.

---

### Task 1: Event badge on its own line (frontend)

**Files:**
- Modify: `frontend/src/components/GameCard.tsx:130-145`
- Test: `frontend/src/components/__tests__/GameCard.test.tsx` (the "postseason occasion" describe)

**Interfaces:** none.

- [ ] **Step 1: Write the failing tests**
  - `PS-F7: the event badge sits on its own line, apart from the kickoff time`: render the card with `event_name: "Edward Jones Big 12 Championship"` and `is_primetime: true`. The badge's parent element must not contain the kickoff time text or "Prime time".
  - `PS-F7: the event badge carries the full name as a tooltip`: `getByText(name)` has `title === name`.
  - `the kickoff time and prime time badge never wrap`: both elements have class `whitespace-nowrap`.
- [ ] **Step 2: Run** `npx jest src/components/__tests__/GameCard.test.tsx`. Expected: the 3 new tests FAIL.
- [ ] **Step 3: Implement.** Render the event badge in its own `mt-3 flex` row between the probability bar and the meta row, with `title={game.event_name}` and the same gold classes, keeping `truncate min-w-0`. Add `whitespace-nowrap shrink-0` to the time span and the Prime Time badge. Keep the badge's existing classes (the PS-F7 gold-tint test pins them).
- [ ] **Step 4: Run** the same command. Expected: all GameCard tests PASS.
- [ ] **Step 5: Commit** `fix(card): give the event name its own line so badges stop truncating`.

### Task 2: Model-vs-market comparison guardrail (backend)

**Files:**
- Modify: `backend/app/services/fact_sheet.py` (`GameFacts`, `build_game_facts`, render after `_market_line`)
- Modify: `backend/app/jobs/predict_week.py` (`facts_for_row`)
- Modify: `backend/app/services/narrate.py` (new rule in `check_narration`; `EXAMPLE_FACTS` gets a market probability)
- Test: `backend/tests/test_market_comparison.py` (new)

**Interfaces:**
- `GameFacts.market_home_prob: float | None = None`. This is the de-vigged market probability for the home team. Set only when a spread is narrated (`spread_home is not None`). When it is None but a spread exists, the helpers derive it with `ml.features._spread_to_prob(spread_home)`.
- `build_game_facts(..., market_home_prob: float | None = None)`, as a new trailing kwarg.
- `model_vs_market(facts: GameFacts) -> str | None` in `fact_sheet.py` returns `"split"`, `"more"`, `"less"` or `"same"`, or None when there is no line. The gap is in points for the model's pick: `gap = 100 * (pick_prob - market_pick_prob)`.
  - `"split"` when `market_favorite(facts)` names the other team.
  - `"same"` when `abs(gap) < COMPARISON_SAME_PTS` (3.0).
  - Otherwise `"more"` or `"less"` by the sign of the gap.
- `market_gap_points(facts) -> float | None` (the raw gap), used by the intensifier check. `COMPARISON_STRONG_PTS = 8.0`.
- The sheet line, after the market line, with no digits:
  - more: "Model vs market: the model is more confident in {pick} than the market."
  - less: "... less confident in {pick} than the market."
  - same: "... about as confident in {pick} as the market."
  - split: "... the model and the market pick different teams."

- [ ] **Step 1: Write the failing tests** in `test_market_comparison.py`, building facts from a small helper. Pick Georgia at 0.7405, spread 9.5 home, market 0.7409 unless noted.
  - `test_sec_well_ahead_is_rejected`: the real 2026-11-30 SEC text "The model puts Georgia at 74%, well ahead of the market laying 9.5 points." fails, with a reason naming the comparison.
  - `test_more_confident_passes_when_gap_is_real`: market 0.66 → "a touch more confident than a market laying 9.5 points" passes.
  - `test_intensifier_needs_a_big_gap`: market 0.70 (gap 4) → "well ahead of the market" fails and "ahead of the market" passes. At market 0.62 (gap 12), "well ahead" passes.
  - `test_less_confident_direction`: market 0.82 → "less confident than the market" passes and "more confident than the market" fails.
  - `test_in_line_claim_needs_a_small_gap`: "right in line with the market" passes at 0.7409 and fails at 0.62.
  - `test_target_model_inverts`: market 0.82 → "the market is more bullish than the model" passes, and the same sentence fails at 0.66.
  - `test_split_pick_rejects_less_and_same`: spread favors the away team, market 0.45 → "less confident than the market" fails.
  - `test_pick_side_agreement_still_passes`: "The betting market agrees, with Georgia favored by 9.5 points." passes at every market value.
  - `test_no_market_prob_falls_back_to_spread`: `market_home_prob=None` with spread 9.5 → the relation is computed from the spread and does not crash.
  - `test_sheet_line_wording` (4 cases): the exact strings above. No sheet line when `spread_home is None`.
  - `test_examples_still_pass`: `check_narration(EXAMPLE_NARRATION, EXAMPLE_FACTS) is None` and the same for the mismatch example (existing tests may already cover this; keep them green).
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_market_comparison.py -q`. Expected: FAIL (the attribute and helper are missing).
- [ ] **Step 3: Implement** the interfaces above.
  - `facts_for_row` passes `float(row["market_home_prob"])` only when `has_market_line` and `has_spread` are both set.
  - Give `EXAMPLE_FACTS` `market_home_prob=0.42`, so the Steelers' 62% vs 58% reads "more".
  - The checker rule `_comparison_reason(text, facts) -> str | None` uses one compiled regex: `(intensifier)? (phrase) (article)? (betting)? (target)`. Targets are the market words (market, vegas, books, sportsbook(s), oddsmakers, line, spread) or `model`. The phrase groups are:
    - MORE: more confident/bullish/optimistic/sure/certain than, higher than, ahead of, above, beyond, outpaces.
    - LESS: less confident/bullish/optimistic/sure/certain than, more cautious/conservative/skeptical/bearish than, lower than, below, behind, short of.
    - SAME: in line with, in step with, in lockstep with, level with, matches/matching, mirrors/mirroring, echoes/echoing, on the same page as, right with, close to.
    - Intensifiers: well, far, much, way, significantly, considerably, miles.
  - A `model` target inverts MORE and LESS. Compare the claim with `model_vs_market`:
    - "split" accepts only MORE.
    - An intensifier needs `abs(gap) >= 8`.
    - No relation (no line) → return None, so the existing market rules apply.
  - Each failure reason names the claim and the sheet's relation, with no digits.
  - Call the rule in `check_narration` after the existing market checks.
- [ ] **Step 4: Run** the new test file plus `tests/test_narrate*.py tests/test_fact_sheet*.py tests/test_predict_week*.py`. Expected: PASS. Update any exact-sheet snapshot test to include the new line, and say so in the commit.
- [ ] **Step 5: Commit** `fix(booth): check model-vs-market comparison wording against the market's probability`.

### Task 3: Release 1.3.1 (docs, version, verification)

**Files:** `frontend/package.json`, `CHANGELOG.md`, `DECISIONS.md`, `CLAUDE.md` (LLM boundary bullet), `diagrams/*` (only those that show the narration guardrail or the card, per `diagrams/README.md`'s re-check table).

- [ ] **Step 1:** Bump to 1.3.1. Add a CHANGELOG `[1.3.1] — 2026-11-30` section. Add a DECISIONS entry "Model-vs-market comparison wording is checked", covering the thresholds 3 and 8, why the sheet carries no market percentage, and the residual: comparisons without a target word, like "even higher on Georgia", are not caught.
- [ ] **Step 2:** Run the full suites:
  - backend: `python -m pytest -q` and `ruff check .`
  - frontend: `npx jest`, `npx tsc --noEmit`, `npm run lint`, `NEXT_PUBLIC_USE_MOCK=1 npm run build`
  - Expected: everything green. Counts are at or above the baseline (backend 2380 passed / 11 xfailed; frontend 233).
- [ ] **Step 3:** In Chrome, check a mock-mode production build (`npm run start`):
  - `/cfb?week=14`-style cards with long event names and Prime Time, at desktop width and at 375px, in light and dark themes;
  - a final-state card with "Called it";
  - an NFL regular card (no badge), to show nothing changed there.
- [ ] **Step 4:** Code review and security review of the branch diff. Fix Critical or Important findings test-first.
- [ ] **Step 5:** Commit the docs, push, open the PR, watch CI, and ask the maintainer before merging. Then merge outside 09:00 to 10:00 UTC, release `v1.3.1` following the `v1.3.0` template, and run a read-only post-deploy check: the footer shows 1.3.1, and the SEC narration has been replaced after the next CFB cron.
