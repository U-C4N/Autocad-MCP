# Roadmap

[README](../README.md) · [Changelog](../CHANGELOG.md)

## 1.7.1

- **Speed.** Win back the headless creation throughput that 1.6 lost against v1.4.0 (criterion 7). Arm the per-call timeout only where a call can block, and remove the per-call work that came with it.
- **The XDATA rework**: chunking, case and budget.

## 1.8

- *In 1.8.0 (first phase, see the [changelog](../CHANGELOG.md)):* the durable operation journal with idempotency across restarts, atomic saves, `drawing_open(recover=True)` (`ezdxf.recover`, first planned for 1.7.1), one typed error envelope, the `property_override` focus, in-place polyline and label edits, region screenshots, and the live engine's target space. *Second phase:* set-based edits (`entity_modify_where`, `layer_rename`, `layer_merge`), `dimension_auto` for a whole part, the QA coverage ledger and compact QA answers, the `dimension_truth` focus with dimensions redrawn on a style change, the tool and write-path policy and the HTTP guard, the AutoLISP read tier, session metrics, the token and call budgets in CI, durable checkpoints with undo after a restart, the atomic `cad_batch` default, `drawing_history`, and search mode by default. *Third phase:* `mech_part_revise` (parametric edit and rebuild of a drawn part, with its model history), obstacle-aware P&ID routing, `pid_project` across sheet files, a headless DWG read through `accoreconsole`, one display refresh per live job and bulk tools as one job, the B40 double-entry pipeline, and ADR 0001.

## 1.8.1

- *Shipped:* `nest_parts` - the drawing's parts copied and turned onto stock sheets (3000 x 1500 by default) with the fewest sheets and the largest offcut, never scaled; every sheet carries a title block with its fill and scrap, in the words the caller passes (any language), and the copies are measured back before the transaction commits.

## 1.9.0

- *Shipped:* the eight tracker fixes (#22, #23, #24, #25, #27, #28, #35, #36), `autocad-mcp doctor` and `autocad-mcp try flange`, `for_each` in `cad_batch`, `next` on error envelopes, `drawing_critique(trace=True)`, evidence badges and `EVIDENCE_FLOOR`, the critique mutation table, the standards clause matrix, `lift_to_model` and `markup_ingest`. Everything earlier releases had deferred to 1.9.0 moved to 1.10.0.

## 1.10

IEC 60617 electrical schematics, reusing the P&ID track's symbol, port and graph machinery. A native .NET worker only if [ADR 0001](adr/0001-native-worker.md)'s rule fires on live measurements.

- **1.10.0:** the transcribed rows for DIN 471/472, DIN 509, DIN 332 and ISO 3601-2 (all eight tables deferred, each waiting on its licensed copy), the LISP write tier, batch lease and `confirm_large`, `cad_batch` step coalescing, the `pid_project` write side, `mech_part_revise`'s reconciliation and keep-the-hand-edit modes, DWG export and AUDIT through `accoreconsole`.

Architecture decisions live in [`docs/adr/`](adr): ADR 0001 records why 1.8.0 ships no native .NET worker and the rule that decides it for 1.10.0.

Features ship when their contracts and limitations are testable — not when they make a longer checklist.
