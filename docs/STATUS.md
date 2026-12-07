# NEXTRADE AI — Master Trade Judge Repair Status

**Scope**: paper/simulated trading only. No broker integration, no live orders, no real-money code paths.
**Repo**: `github.com/CY3ER-CAT/nextrade-ai` · branch `master` · baseline `a29cdf1`
**Date**: 2026-12-07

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

- 43 pre-existing tests still pass, untouched.
- 23 new tests in `backend/tests/test_judge_findings.py`.
- Baseline claimed "10 test_api errors" was false: those came from post-commit edits,
  not from `a29cdf1`. With the file reverted the suite was green.
- There were **no Judge tests** before this change
  (`grep -rln "judge\|Judge" backend/tests/` returned nothing).

---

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
| F8 | Historical queries ignored strategy/timeframe; `timeframe` key missing. | **PARTIAL** | `test_f8_historical_trades_filter_by_strategy` — strategy filter added and `timeframe` exposed. `Trade` has no `timeframe` column, so filtering by timeframe needs a migration (not done). |
| F9 | `_get_strategy_health` inserted a row during a read. | **FIXED** | `test_f9_health_lookup_is_read_only` |
| F10 | `_submit_to_risk_engine` was a stub; never called `evaluate_trade`. | **FIXED** | `test_f10_risk_gate_uses_real_engine_and_can_reject`, `test_f10_judge_rejection_is_never_upgraded_by_risk` |
| F11 | Duplicate top-level imports. | **FIXED** | `test_f11_no_duplicate_imports` |
| F12 | No learning loop; patterns never read; health/learning never updated. | **PARTIAL** | `test_f12_loss_analysis_updates_learning_and_health` — loss analysis now writes `JudgeLearningRecord`, updates `JudgeStrategyHealth`, and reads `JudgeFailurePattern`. `JudgeDecision.failure_pattern_id` is still not populated for live decisions (needs a decision-level matcher). |
| F13 | `/judge/analyze` fabricated 20 agent outputs, market data and news. | **FIXED (code), UNTESTED (runtime)** | `test_f13_analyze_route_has_no_fabricated_inputs` (static). Route now runs the real `SupervisorAgent` pipeline and fails closed (503) on DEMO data or missing agent outputs. Not executed against live data/Ollama. |
| F14 | Judge was absent from signal→order paths. | **FIXED (signal path)** / **static only (manual)** | `test_f14_signal_endpoint_blocks_when_judge_rejects` (functional: Judge rejection → 409), `test_f14_signal_order_path_invokes_judge`, `test_f14_manual_order_path_invokes_judge` (static). Manual `/orders` functional path not run. |
| F15 | No Judge pytest tests. | **FIXED** | 23 tests in `backend/tests/test_judge_findings.py` |
| F16 | Audit docs overclaim ("fully verified", fixed-but-reverted findings). | **PARTIAL** | A `SUPERSEDED — NOT VERIFIED` banner was prepended to the 7 audit docs; they were not deleted (destructive action, needs approval). No overclaiming text was silently removed. |
| F17 | `data/nextrade.db*`, `logs/`, `frontend/dist/`, `__pycache__/` tracked in git. | **OPEN** | Still tracked. Untracking changes the repo index, so it was deferred pending approval. |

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

- F17: untrack generated artifacts (needs approval, changes repo index).
- F8: add a `timeframe` column to `Trade` (migration) if timeframe filtering is required.
- F12: populate `JudgeDecision.failure_pattern_id` in the live decision path.
- F13: execute `/judge/analyze` against live market data + Ollama (currently static only).
- F14: functional test for manual `/orders` path.
- Phase 2 learning loop expansion and Phase 3 edge measurement were **not started**
  because Phase 1 acceptance is not fully demonstrated yet.
