# What it draws

[README](../README.md) · [Changelog](../CHANGELOG.md)

Every sheet here was drawn by the server's own tools and rendered headlessly. The command under each one rebuilds it.

## A spur gear

<img src="assets/autocad-mcp-showcase.png" alt="ISO A3 sheet with zones: a module-6, 24-tooth spur gear with a keyed bore and full centre lines, its hatched section A-A cut along the keyway, six ISO 129 dimensions with the bore at Ø40 H7, an Ra 1.6 surface-texture symbol, a gear-data note, an ISO 7200 title block and a revision row" width="900">

**Not a mockup.** Every line on this A3 sheet was drawn by the tools this server exposes — an ISO 5457 frame with zones, involute gear geometry (m6, z24), a DIN 6885 keyed bore, the section A-A cut along the keyway with hatched faces, centre lines, an ISO 128-40 cutting plane, an Ra 1.6 surface-texture symbol, six ISO 129 dimensions with the bore at `Ø40 H7 +0.025 / 0` from the ISO 286 tables, an ISO 7200 title block and a revision row — then rendered headlessly by `view_render`. `drawing_critique(focus=None)` returns **0 issues** and the finalize gate scores it **100** (grade A) over 176 entities. Rebuild it with `python scripts/render_readme_showcase.py`.

## A flange coupling

<img src="assets/mech-showcase.png" alt="ISO A3 flange-coupling sheet: the hub's end view with four holes on a Ø110 pitch circle, its hatched section A-A dimensioned Ø40 H7, Ø70, Ø140, R3, 18 and 70, a keyed shaft with its end view, four ISO 4014 M12x60 bolts and four ISO 4032 nuts as blocks, a parts list with linked balloons, an ISO 5457 frame with zones and an ISO 7200 title block" width="900">

**A mechanical sheet, gated.** A flange coupling from two part models: `mech_part_draw` draws the hub's end view and the keyed shaft, `mech_view_add` adds the hatched section A-A, and the four M12 clearance holes are a `mech_hole_pattern` on a Ø110 pitch circle. Every diameter sits on its own station — bore `Ø40 H7`, boss Ø70, flange Ø140, shaft `Ø40 k6` — with ISO 21920-1 surface-texture symbols on the machined seats. The four ISO 4014 M12×60 bolts and four ISO 4032 nuts are blocks that carry XDATA, so the ISO 7573 parts list (2 rows, 4 each) is read off the drawing and its balloons are linked to them. `drawing_critique(focus=None)` returns **0 issues** and `drawing_finalize` scores it **100** (grade A) over 253 entities. Rebuild it with `python scripts/render_readme_mech.py`.

## An apartment plan

<img src="assets/arch-showcase.png" alt="A2 apartment plan at 1:50 on its paper layout: a hatched brick ring split into five rooms by aerated-concrete partitions, five doors, five windows, a straight stair, furniture and sanitary blocks, a structural grid, a north arrow, section marks, exterior dimension chains, room labels with measured areas, and door, window and room schedules" width="900">

**A floor plan whose areas nobody typed.** An A2 apartment plan at 1:50, rendered from its paper layout. One `arch_plan_from_spec` transaction draws a 250 mm brick ring, splits it into five rooms with 100 mm AAC partitions, hosts five doors and five windows in their walls, adds a straight stair and sets out the door, window and room schedules as tables. The engine measured each room off its wall faces — living 19.27 m², bedroom 13.99 m², 57.20 m² in total — and no area was typed. `arch_grid`, `arch_dimension_chains`, `arch_symbol` (north arrow, section marks) and 15 catalogue blocks finish it. `drawing_critique(focus=None)` returns **0 issues** and the finalize gate scores it **100** (grade A). Rebuild it with `python scripts/render_readme_arch.py`.

## A feed-and-reaction P&ID

<img src="assets/pid-showcase.png" alt="A3 feed-and-reaction P&ID: a feed tank, two centrifugal pumps, a shell-and-tube cooler and a reactor joined by numbered process and cooling-water lines routed round the symbols, three ISA-5.1 control loops with diaphragm control valves, two pressure gauges, four off-page connectors, notes, an ISO 5457 frame with zones and an ISO 7200 title block" width="900">

**The same server as a P&ID drafter.** `pid_from_spec` drew this A3 feed-and-reaction sheet in one transaction, routed round every symbol (`routing: "avoid"`): a feed tank, two centrifugal pumps, a shell-and-tube cooler, a reactor, three ISA-5.1 control loops with diaphragm valves, two pressure gauges and four off-page connectors. Then `pid_graph` read the sheet back: 21 nodes, 19 edges, 0 dangling ends, `confidence_min` 1.0. `drawing_critique(focus=None)` returns **0 issues** and the finalize gate scores it **100**. Rebuild it with `python scripts/render_readme_pid.py`.

## The P&ID catalogue

<img src="assets/pid-catalog.png" alt="Contact sheet of the 43 P&ID catalogue symbols: valve bodies with actuators, pumps and compressors, heat exchangers, vessels, instrument bubbles, line markers and connectors" width="900">

**The catalogue, authored in code.** 43 ISO 10628-2 / ISA-5.1 symbols: 11 valve bodies × 6 actuators, 6 rotating machines, 4 heat exchangers, 6 parametric vessels, 7 inline items, the instrument bubble in 4 types × 5 locations, 5 line markers and 3 connectors. Every one was placed through `pid_symbol_insert`'s own path. Rebuild it with `python scripts/render_pid_catalog.py`.
