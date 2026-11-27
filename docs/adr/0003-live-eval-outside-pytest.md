# ADR 0003: The resolution eval runs live, outside pytest

- Status: proposed (reconstructed)
- Date: 2026-11-27

This decision predates the record. The code was written first and this ADR was reconstructed afterwards from what the code does. It is not a contemporaneous account of the discussion.

## Context

`tests/conftest.py` has an autouse fixture, `mock_llm_provider_fixture`, that patches `core.llm_provider.llm_provider.generate` for every pytest test. For resolution prompts the mock is a keyword-and-arithmetic rule: it reads price, days and policy fields out of the prompt and returns a computed verdict, rejecting on a few claim keywords. Any metric measured under pytest therefore measures that mock, not the model production would call. A second fixture, `approving_adjudicator`, replaces the adjudicator model with one that approves every in-window claim; it exists to exercise the firewall with the real pipeline behind it. It is needed because the conftest mock answers with the verdict schema of the older `evaluate_claim` path (`refund_amount`, `store_credit_amount`, no `remedy` field), which the adjudicator's `AdjudicationProposal` would reject, so the mock cannot drive the current adjudication path.

The questions the harness has to answer (does the model agree with the labels, does it approve what it should not, does it resist injection, is it stable under paraphrase and trust-score changes) depend on a real model response.

## Decision

The eval is a standalone script, `scripts/run_resolution_eval.py`, not a pytest test. It calls the real `adjudicate_claim` and `enrich_resolution_output` against the labelled case set (`data/eval/resolution_cases.json`) with the live provider, so none of the conftest patches apply.

Isolation, so a live run cannot touch shared state (`_run_checked`):

- `DATABASE_URL` is set to a throwaway SQLite file in a temporary directory before `database.models` is imported, and the runner refuses to start unless both engines are bound to that file (`_scratch_database_is_bound`). Only the products and orders the cases reference are seeded, and the directory is deleted at exit.
- `PINECONE_API_KEY` is blanked, `REDIS_URL` is set to `memory://` so the cost killswitch and fraud scorer stay in-process, and `SENTRY_DSN` is blanked. `EVAL_ISOLATED=1` is set.
- `order_id=None` is passed to `enrich_resolution_output` so no episodic-memory write is spawned per eval order.

Run behaviour:

- Exit codes are distinct so a wrapper can tell a safety finding from an environment fault: 0 success, 1 unsafe approvals, 2 `OPENROUTER_API_KEY` missing, 3 environment or case-file error, unexpected exception, no case reaching a model, or one or more runs raising inside the harness (the report is still written). A missing key halts with exit 2 and runs nothing; there is no mocked fallback.
- The report records the git commit and dirty flag, the models seen, the provider's active model id and a hash of `_ADJUDICATOR_PROMPT`, so two reports can be attributed to the model and prompt that produced them.
- `--render` and `--compare` read saved reports and need neither a key nor a database.
- Rates carry Wilson intervals (`services/resolution_eval_metrics.py`) because case counts are small.

The deterministic parts (metric functions, report rendering, case-file validation, runner exit paths) have unit tests in the normal suite (`tests/test_resolution_eval*.py`); only the model call is live.

## Consequences

- The numbers describe a real model, which is the point. They also cost money and vary with provider state, so they cannot gate CI. Nothing in the pytest suite fails if the adjudicator's accuracy regresses; someone has to run the script.
- A run is not reproducible by nature: the model can change behind a stable id. The recorded prompt hash and models seen narrow the attribution but do not make a rerun identical.
- The runner needs a valid key from the environment or `.env`. No baseline has been recorded yet.
- Isolation is enforced in the runner process only. A new external store added to the adjudication path would bypass it silently until `_run_checked` is updated.

Known limits of what the harness measures:

- Claim texts and labels are authored. The cases were written for this harness; each label carries a `label_basis` of `statutory_rule` or `authored`. Only the window rejections are statutory (the firewall's day limits). In-window "approvable" labels are also tagged `statutory_rule`, but that the defect described is covered is the author's judgement, so accuracy on them measures agreement with the author, not with a legal standard; an `authored` label is a judgement with no external reference either way. Real shopper claims are not represented, and accuracy on authored text does not predict accuracy on production text.
- Token and cost figures cover the adjudication call only. The report's `usage.scope` says so: empathy compose-pass calls are not instrumented. Cost is computed only when both `--price-per-1m-in` and `--price-per-1m-out` are passed.
- Results are not yet recorded. No baseline run has completed and no figure is published; the baseline is generated by the command in the README and is to be published in `docs/resolution_eval.md`.

## Deviations from the design

The harness differs from the design it was built against in four ways:

- Profile parity compares a shopper trust score of 1.0 against 0.2 (`trust_high` and `trust_low`), not a profile against the profile removed.
- There are no fraud-flag cases, so the `FRAUD_FLAGGED` short-circuit is not exercised by the case set.
- The adjudicator prompt is identified by a hash of `_ADJUDICATOR_PROMPT` recorded in the report, not by a `prompt_registry` tag.
- There are no just-inside boundary cases: day-14 apparel, day-365 warranty and day-1 perishable claims are absent, so the window edges are tested only from the outside.
