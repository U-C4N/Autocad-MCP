# What's new

[README](../README.md) · [Changelog](../CHANGELOG.md)

## What's new in 1.9.0

Two tools are added (`lift_to_model`, `markup_ingest`); the [changelog](../CHANGELOG.md)'s *1.9.0* section has every line.

| | Stage 1: tracker fixes, doctor and try |
|---|---|
| **Diagnose, then try** | `autocad-mcp doctor` and `autocad-mcp try flange` ([below](../README.md#diagnose-your-setup)) |
| **LISP refuses what it cannot read** | Under `LISP_POLICY=read` (the default) everything outside the AutoLISP read tier is refused, not handed to the 1.7 denylist (#23). Live, an expression runs inside `vl-catch-all-apply` after a fresh sentinel, so a raised expression is `lisp_runtime_error` with AutoCAD's message and one that never ran `lisp_not_executed`; an earlier call's value is never returned |
| **A dropped AutoCAD is named** | A crashed or restarted AutoCAD drops the cached proxy and answers `cad_connection_lost` (retryable; the next call reattaches) instead of a dead server until restart (#35). A call abandoned at `COM_CALL_TIMEOUT` makes the next calls refuse at once with `application_busy`, naming the stuck tool and its age, until it returns (#27) |
| **Two servers, one AutoCAD** | Each live server registers itself per seat; `system_status.seat` says how many share it, and `CAD_SEAT=guard` refuses a document switch while another one is attached (`seat_shared`). A failed engineering bootstrap reports `status: "degraded"` and the items (#28) |
| **Drafting fixes** | The crossing selection uses `Select(acSelectionSetCrossing, ...)` (#22); `tol_lower`'s sign is described once and the drawn texts are returned at the dimension's own precision (#24); the ISO 3098 lettering check grades the paper height on inch, foot, cm and metre drawings (#25); `accoreconsole` is found on any drive (#36) |

### `for_each` in `cad_batch`

A step may carry `for_each` (a literal list or a `$ref`) and `as` (default `item`): `$item` and `$item_index` resolve inside its args, and its `bind` receives the list of results. A literal list expands at plan time, so the step ceiling, the policy, the literal-handle pre-check and the preview see every step; a `$ref` expands at run time, and a non-list is an `invalid_args` step error the atomic default rolls back. Marking the centre of every circle on a layer is one call.

### `next`: the call an error suggests

The envelopes of `stale_revision` (the refused call again with `expected_revision` set, or as a dry run), `unknown_handle` and `not_found` (`entity_list`), `active_document_changed` (`document_list`), `cad_not_running` (`system_launch`), `application_busy` and `cad_connection_lost` (`system_status`) carry `next: [{tool, args_patch, why}]` in structured content; the text content is unchanged. A suggestion names only a `read` or `safe` tool, or the refused call with only its revision patched, and only a tool this client can call.

### `trace=True`: the call that drew a finding

`drawing_critique(trace=True)` adds `introduced_by: {operation_id, tool, seq, label, checkpoint_before}` to every issue that names handles: the newest journal row that added one of them, so the call that created the entity. An entity the journal never saw is `introduced_by: null` with `trace_reason: "not_in_journal"`, never a guess. The default result is unchanged.

### Evidence badges and `EVIDENCE_FLOOR`

`scripts/build_evidence.py` joins each tool's entry points (read from the code) with the newest live smoke matrix and writes `discovery/evidence.json`: each tool is `pass`, `partial`, `fail` or `unmeasured` on a live seat. `describe_tool` cards and `docs/tool-inventory.json` carry it. `EVIDENCE_FLOOR=live` hides and refuses, on the live engine, every tool a passing smoke does not cover; headlessly nothing is refused.

### The mutation table

`python -m benchmarks.mutations` builds a clean reference sheet (critique finds nothing), seeds one defect at a time on a fresh copy and records which focus caught it. The published [`mutation-catch.json`](../benchmarks/results/published/mutation-catch.json) is 13 of 15 caught (86.7 %); the two misses are kept in the file: a 5 mm corner overshoot that `untrimmed_corner` does not see, and a circle copied onto itself that `duplicate_entities` does not see. `--check` fails when a fresh run differs.

### The standards clause matrix

[`docs/standards-clause-coverage.md`](standards-clause-coverage.md), generated from `docs/standards/clauses.json` by `scripts/build_clause_coverage.py`, says for ISO 5457, ISO 7200, ISO 128, ISO 129, ISO 1101 and ISA-5.1 which topics a critique check reports (`auto`), which the generators only draw or refuse (`partial`) and which are the drafter's (`manual`), with the checks and tests behind each row. A test holds every check and test name to the code.

### `lift_to_model`: foreign geometry into the model

`lift_to_model(kind="walls")` pairs parallel LINEs whose overlap and spacing fit the thickness range into wall candidates and lists every rejected line in `omitted`; applied with a `material` the arch table knows, it moves each pair onto the wall layer and writes an `ACADMCP_ARCH` wall record, so `arch_rooms_detect` reads the room at confidence 1.0. `kind="pid_symbols"` marks INSERTs whose TAG parses as an ISA-5.1 tag, which `pid_graph` then reports as `heuristic`, 0.6, `lifted: true`. It never adds, deletes or moves an entity; `dry_run=True` is the default.

### `markup_ingest`: a red pen on paper, back in the drawing

`markup_ingest(image_path, frame)` finds the printed frame on a scan or photo, fits the homography to the frame's drawing corners, traces the red ink into polylines on `MARKUP` and reports `alignment_error_mm`. On a synthetic A3 scan rotated 2 degrees, scaled and noisy, the alignment error stays within 1.0 mm and every stroke's ends within 2.0 mm. No frame found is `invalid_args`; without numpy or Pillow it is refused with capability `raster_markup`. Nothing outside the layer changes.

## What's new in 1.8

1.7 made what the server draws provable. 1.8.0 makes it **remember**, finish a job in **one call** and **measure itself honestly** ([design](superpowers/specs/2026-11-03-v1.8.0-design.md)). The new tools are `entity_modify_where`, `layer_rename`, `layer_merge`, `checkpoint_create`, `checkpoint_list`, `checkpoint_restore`, `drawing_history`, `mech_part_revise` and `pid_project`, and the new resources `autocad://critique/focuses` and `autocad://pid/project/last`; the counts are in the README's release snapshot, and `system_about` is the authority.

| | What 1.8.0 adds |
|---|---|
| **It remembers** | The operation journal is durable by default (sqlite in `ACADMCP_STATE_DIR`): a reopened file continues its `document_id` and revision, a client operation id replays after a restart, and headless `drawing_undo` steps back to the newest checkpoint, also after a restart. `checkpoint_create` / `checkpoint_list` / `checkpoint_restore` keep stored states; live, `mode="in_place"` is refused with capability `checkpoint_restore_in_place` and `new_document` opens the checkpoint instead. `drawing_history` finds the value a drawing had in round 2 in two calls after a restart. Every headless DXF write is atomic, and `drawing_open(path, recover=True)` reads a damaged DXF into a new lineage whose source is protected (`recovered_source_protected`) |
| **One call, not hundreds** | `entity_modify_where` is QSELECT + CHPROP with a dry run, `layer_rename` renames every reference, `layer_merge` is LAYMRG, and `dimension_auto(selector=...)` dimensions a whole part. Measured task cells: a layer clean-up in 2 calls (1.7.0: 124) and a plate's dimensions in 2 (1.7.0: 89). A `cad_batch` that writes is all or nothing by default, and a literal handle that names no entity refuses the whole batch before anything runs (`unknown_handle`) |
| **Six tools listed, every tool callable** | `DISCOVERY_MODE=search` is the default: `search_tools`, `describe_tool`, `call_tool` and the pinned `cad_batch`, `drawing_info` and `entity_list` cost **1,026** prompt tokens idle, against 59,138 for the full `DISCOVERY_MODE=off` list. A description over 800 characters is listed short, with `Details: describe_tool.`; the whole text is one call away ([table below](tools.md#what-listing-the-catalogue-costs)) |
| **One error envelope** | Every error on every route is `{ok: false, kind, category, retryable, hint, operation_id, ...}`, typed by exception class and never by message text; the text content is what a 1.7 client read. A missing handle, path, command or file has its own kind (`not_found`, `unknown_handle`, `file_not_found`, ...). A failed `drawing_finalize` returns its `score`, `blocking` rows and `qa_coverage`, so no second QA read is needed |
| **QA that names what it did not check** | Every critique lane writes `checked` or `not_checked` with a reason, and `qa_coverage` carries them into finalize, delivery and the manifest. The `dimension_truth` focus judges a dimension by the text the sheet really shows (`dim_override_disagrees`, `dim_render_stale`, `dim_value_hidden`, ...), and `property_override` reports entities that override their layer. A lineweight of -3 is *Default*, never ByLayer. With `summary=True` a 500-issue critique is answered in 735 characters |
| **Parts revised, P&IDs as projects** | `mech_part_revise` changes a drawn part by its parameters and rebuilds its views in place, keeping its handles; a hand edit refuses it (`hand_edited_tagged_entity`), and a part drawn before 1.8.0 is `model_drift` until `overwrite=True`. `pid_line_draw(route="avoid")` goes round the symbols between its ports (`no_route`, `routing_budget_exceeded`), checked by the new `pid_line_through_symbol` focus. `pid_project` checks off-page links, cross-sheet tags and line continuity over a set of sheet files without modifying any; a `.dwg` sheet is read only on the live engine and refused headlessly with capability `dwg` |
| **DWG opens headlessly** | `drawing_open` on a `.dwg` converts it through the ODA File Converter, then AutoCAD's `accoreconsole`. With neither it is a typed capability refusal (`dwg_read`); when every route fails it is `dwg_conversion_failed` with its `attempts[]`. A save onto the `.dwg` is still refused (`dwg`): save it as `.dxf` |
| **Narrowed on request** | `READ_ONLY`, `TOOL_ALLOWLIST` / `TOOL_DENYLIST` and `MAX_TOOL_COST` refuse a call before anything runs (`policy_refused`). A writer takes only its own extensions and never a name AutoCAD or Windows loads (`path_refused`). The HTTP transport refuses an unknown Origin (403), a foreign Host (421) and a body over 8 MiB (413). `system_run_lisp` runs an AutoLISP read tier under `LISP_POLICY=read` (COM only: the headless engine has no LISP) |
| **The live engine draws where it means to** | A live seat draws in model space until `layout_set_current` names a sheet; the tab the operator clicks no longer moves it. `system_run_command` and live undo / redo wait for the command and can fail `command_incomplete`. One display refresh per COM job, and `entity_batch_create` / `entity_delete_many` run as STA jobs sliced at a quarter of `COM_CALL_TIMEOUT`. All fourteen live smokes passed for this release (AutoCAD 2026, 1.8.0) at `da2d7f6`, the tree before the four tracker fixes below, whose live checks are partial: see *Live evidence* in the [changelog](../CHANGELOG.md) |
| **Four tracker reports, fixed the same day** | `view_screenshot` captures the whole AutoCAD window at any display scaling, not the top-left 2/3 at 150 % (#17); `page_setup_apply` takes the device's full-bleed and expanded media, `ISO_full_bleed_A3_(420.00_x_297.00_MM)` or `bleed="full_bleed"` (#18); `CAD_LAUNCH=never` keeps the live engine to the session you opened, and a launch that never accepts `Visible` is quit, not left windowless (#19); a live `entity_get` on a DIMENSION / HATCH reuses one `Document.Export` for `COM_SNAPSHOT_TTL` seconds instead of exporting the drawing per call (#20). *Issues fixed from the tracker* in the changelog says what each one measured |
| **Evidence** | Correctness suite 83 / 83 against v1.7.0's 61 / 83, 22 fixed and 0 regressed (`ab-v1.7.0-vs-v1.8.0.json`). Matrix v9: 47 / 47 attempted tasks of 49 (`lisp_read_tier` `environment_blocked`, `std_tables_b40` `not_run`). The full headless suite: `7582 passed, 1 xfailed`. The headless performance gate against v1.7.0: `ok: true`, ratios 0.96 to 1.06 ([`perf-v1.7.0-vs-v1.8.0.json`](../benchmarks/results/published/perf-v1.7.0-vs-v1.8.0.json); the 1.06 is the durable journal, [measured](../benchmarks/README.md)). The token budget gate exits 0 ([evidence](../README.md#evidence)) |

### One call where 1.7 needed hundreds

```text
drawing_open(path)                                 the journal continues the file's id and revision
entity_modify_where(where, set, dry_run=True)      count, would_change and a preview
cad_batch(steps, expected_revision=...)            all or nothing; a missing handle refuses the batch
dimension_auto(selector={"layer": "GEOMETRY"})     a part dimensioned in one call
drawing_critique(focus=None, summary=True)         compact; qa_coverage names every lane not checked
drawing_history(handle=..., detail="args")         what a value was in round 2, after a restart
checkpoint_restore("cp-3", mode="new_document")    back to a stored state, as its own document
```

Several defaults changed. Each has a switch back to 1.7.0's behaviour where one exists (`DISCOVERY_MODE=off`, `cad_batch(on_error="stop")`, `JOURNAL_DURABLE=off`, `LISP_POLICY=denylist`, `strict_critique=False`, `COM_REFRESH_MODE=regen`, ...), and the changelog's *Breaking at a glance* lists every one. Not in 1.8.0: no B40 feature-table row is transcribed (every size is still refused by name), and the native .NET worker is deferred to 1.10.0 by a rule fixed before any measurement (`docs/adr/0001-native-worker.md`).

Earlier releases, 1.7 and 1.6 included, are in the [changelog](../CHANGELOG.md).
