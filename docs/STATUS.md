# NEXTRADE AI — Master Trade Judge Repair Status

**Scope**: paper/simulated trading only. No broker integration, no live orders, no real-money code paths.
**Repo**: `github.com/CY3ER-CAT/nextrade-ai` · branch `master` · baseline `a29cdf1`
**Date**: 2026-12-07 · updated 2026-12-15

> Single source of truth. A finding is **FIXED** only when a named pytest test
> exercises it and the full backend suite passes. **PARTIAL** means the named test
> passes but a documented limitation remains. **OPEN** means the bug remains.
> **UNTESTED (runtime)** means only a static/unit test exists.

---

## Test results (raw)

Baseline before any source edit (`a29cdf1`, no changes):

```text
$ cd /Users/naveenprasanth/nextrade-ai/backend && \
  /Users/naveenprasanth/nextrade-ai/.venv/bin/python -m pytest -q
43 passed, 1 warning in 1.74s
```

After the repair:

```text
$ /Users/naveenprasanth/nextrade-ai/.venv/bin/python -m pytest -q
66 passed, 1 warning in 2.75s
```

2026-12-15, after closing the remaining findings:

```text
$ cd backend && ../.venv/bin/python -m pytest -q
94 passed, 1 warning
$ cd frontend && npx vitest run
Test Files  2 passed (2) · Tests  7 passed (7)
$ cd frontend && npm run build      # tsc -b && vite build
✓ built
```

- 43 pre-existing tests still pass, untouched.
- 23 new tests in `backend/tests/test_judge_findings.py`.
- Baseline claimed "10 test_api errors" was false: those came from post-commit edits,
  not from `a29cdf1`. With the file reverted the suite was green.
- There were **no Judge tests** before this change
  (`grep -rln "judge\|Judge" backend/tests/` returned nothing).

---

2026-12-16, after the trading-correctness review (bugs reproduced first in
`backend/tests/test_regressions.py`; broad rules in `test_matrix_engines.py` and
`test_matrix_trading.py`). Tests no longer use the network. Run `./scripts/test.sh`
for current results.

## Findings

| # | Finding | Status | Named proof |
|---|---------|--------|-------------|
| F1 | `_submit_to_risk_engine` read `decision.stop_loss` (no such column) → `AttributeError` on APPROVED. | **FIXED** | `test_f1_risk_gate_does_not_read_missing_stop_loss` |
| F2 | `_record_decision` looked up by `signal_id=None` and overwrote the first NULL row. | **FIXED** | `test_f2_record_decision_inserts_each_decision` |
| F3 | Decision/action vocabularies were scattered; internal `"WAIT"` sentinel. | **FIXED** | `test_f3_valid_vocabularies_are_defined_once` |
| F4 | `_parse_judge_json` silently repaired/approved malformed output. | **FIXED** | `test_f4_incomplete_judge_json_never_approves`, `test_f4_invalid_json_fails_closed`, `test_f4_confidence_out_of_range_is_rejected` |
| F5 | `_classify_loss` implemented ~6 of 13 categories, no allowed-label validation. | **FIXED** | `test_f5_thirteen_loss_categories_exist`, `test_f5_classify_loss_returns_declared_category` |
| F6 | Conflict detection compared trend to bullish/bearish and sentiment to BUY/SELL; also popped the only direction before the check. | **FIXED** | `test_f6_aligned_sentiment_and_trend_do_not_conflict`, `test_f6_opposing_sentiment_is_a_conflict` |
| F7 | `max_drawdown` was `max(pnl) - min(pnl)`. | **FIXED** | `test_f7_max_drawdown_uses_equity_curve` |
| F8 | Historical queries ignored strategy/timeframe; `timeframe` key missing. | **FIXED** | `test_f8_historical_trades_filter_by_strategy`, `tests/test_timeframe.py` (6 tests). `Trade.timeframe` added; closed trades inherit the entry order's timeframe; signal orders store the signal's timeframe; manual orders store NULL instead of a fake `1d`. Judge queries filter by timeframe and keep NULL (legacy) rows visible. Startup adds the missing `orders.timeframe`/`trades.timeframe` columns in place (verified on a copy of the real DB: 7 trades / 15 orders preserved). |
| F9 | `_get_strategy_health` inserted a row during a read. | **FIXED** | `test_f9_health_lookup_is_read_only` |
| F10 | `_submit_to_risk_engine` was a stub; never called `evaluate_trade`. | **FIXED** | `test_f10_risk_gate_uses_real_engine_and_can_reject`, `test_f10_judge_rejection_is_never_upgraded_by_risk` |
| F11 | Duplicate top-level imports. | **FIXED** | `test_f11_no_duplicate_imports` |
| F12 | No learning loop; patterns never read; health/learning never updated. | **FIXED** | `test_f12_loss_analysis_updates_learning_and_health`, `test_f12_live_decision_records_matched_failure_pattern`, `test_f12_no_pattern_leaves_decision_unlinked`. Live decisions store `failure_pattern_id` of the confirmed pattern they match. |
| F13 | `/judge/analyze` fabricated 20 agent outputs, market data and news. | **FIXED, runtime verified** | `test_f13_analyze_route_has_no_fabricated_inputs` (static) plus a live run on 2026-12-15: `POST /judge/analyze` for AAPL with live Yahoo data and `qwen3.5:9b` returned HTTP 200 in ~48 s with a model-written explanation (see F18–F20 for the bugs this run exposed). |
| F14 | Judge was absent from signal→order paths. | **FIXED** | `test_f14_signal_endpoint_blocks_when_judge_rejects` (signal path) and `test_f14_manual_order_endpoint_blocked_by_real_judge` (real `POST /orders`, real Judge, no mocking of the Judge: 409 and no order row created). |
| F15 | No Judge pytest tests. | **FIXED** | 23 tests in `backend/tests/test_judge_findings.py` |
| F16 | Audit docs overclaim ("fully verified", fixed-but-reverted findings). | **PARTIAL** | A `SUPERSEDED — NOT VERIFIED` banner was prepended to the 7 audit docs; they were not deleted (destructive action, needs approval). No overclaiming text was silently removed. |
| F17 | `data/nextrade.db*`, `logs/`, `frontend/dist/`, `__pycache__/` tracked in git. | **FIXED** | 114 generated files removed from the index with `git rm --cached` (kept on disk); full `.gitignore` written. |
| F18 | Judge LLM call used DEEP/thinking mode with a 1024-token cap: the model spent every token thinking and returned empty content, so every live explanation was discarded. The prompt also referred to a schema it never gave. | **FIXED, runtime verified** | `test_judge_llm_call_uses_json_mode_and_states_the_schema`. Now FAST mode + Ollama JSON mode + explicit schema + the deterministic verdict in the prompt. Live: 277 tokens, content accepted. LLM still cannot approve or upgrade. |
| F19 | `/judge/analyze` (`receive_signal`) saved decisions without `instrument_id` / `strategy_slug`. | **FIXED** | `test_analyze_pipeline_records_instrument_and_strategy`; live row verified. |
| F20 | `receive_signal` could return `APPROVED` with `risk_approved: false` (no `BLOCKED_BY_RISK` downgrade, unlike `evaluate_order`). | **FIXED** | `test_analyze_pipeline_blocks_approval_the_risk_engine_refuses`. |
| F21 | Real DB lacked `orders.timeframe` although the model declared it; any order query would fail on an existing install. | **FIXED** | Additive startup migration, `test_f8_migration_adds_missing_columns_to_old_database`. |
| F22 | Shared Ollama HTTP client reused across event loops; closing it at shutdown raised `Event loop is closed`. | **FIXED** | Client is bound to its loop and recreated on a new one; suite green on repeated runs with Ollama running. |
| F23 | Frontend `npm test` failed: no tests and a missing `src/test/setup.ts`. | **FIXED** | `src/lib/format.test.ts`, `src/services/api.test.ts` (7 tests). |

---

## Key safety properties now tested

- **LLM cannot approve or upgrade.** `_generate_decision` computes the deterministic
  verdict first and merges the LLM verdict by strictness ordering.
  Proof: `test_llm_cannot_upgrade_a_deterministic_rejection` (LLM says APPROVED, no
  stop-loss → final `REJECTED`) and `test_llm_can_downgrade_an_approval`
  (deterministic APPROVED, LLM says WAITING → final `WAITING`).
- **Risk engine has final authority.** `test_f10_risk_gate_uses_real_engine_and_can_reject`
  proves the real engine rejects a stop above entry that the old stub approved.
- **Judge rejection is never upgraded by risk.** `test_f10_judge_rejection_is_never_upgraded_by_risk`.
- **Every Judge decision is inserted, never overwritten.** `test_f2_record_decision_inserts_each_decision`.
- **Malformed LLM JSON fails closed.** Three F4 tests.
- **Order paths fail closed.** `test_f14_signal_endpoint_blocks_when_judge_rejects`
  proves a Judge rejection returns 409 before any order is created.

---

## Constraints still enforced

1. Paper/simulated only; no broker, no real money.
2. Risk engine keeps final authority; Judge can only be equal or stricter.
3. LLM writes explanation/caution only; approval is deterministic.
4. Learning touches Judge health/patterns/learning records only — never risk limits,
   stop-loss rules or position sizing.
5. Manual orders stay separate from signal-driven paths and still pass the risk engine.

---

## Not done / next

- `JudgeDecision.signal_id` is not set on the `/judge/analyze` path (it has no persisted signal).
- Phase 2 learning-loop expansion and Phase 3 edge measurement are still not started.
- The 7 older audit docs keep their `SUPERSEDED — NOT VERIFIED` banner (F16); deleting them needs approval.
