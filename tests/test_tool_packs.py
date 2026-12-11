# tests/test_tool_packs.py
"""TOOL_PACKS: advertise only the vertical packs a client uses; core is always on.

v1.6 track E adds the `settings` pack: the 22 SECTION 20 environment tools.
Styles (SECTION 18) and page setup / templates (SECTION 19) are drafting
essentials and stay in `core`, so `TOOL_PACKS=core` hides the environment
surface and nothing else.

v1.6 tracks B+G add the `mech` pack: SECTION 21's six part-model tools and
SECTION 22's three standard-parts tools and SECTION 23's five annotation
symbols - 14 in all. SECTION 24 (the sheet: frames, title blocks, revisions,
the parts list, balloons, xrefs, images, DWG) stays in `core` - universal
drafting, not a vertical - and files under its own `sheet` group.

v1.6 track F adds the `arch` pack: SECTION 25's twelve architectural tools -
the wall network, openings, stairs, rooms and their reader, schedules, the
grid and symbols, the furniture and sanitary catalogue, the exterior chains
and the whole plan from one spec. Lean gains four of them.

v1.6 track H adds the `plant` pack: SECTION 27's two takeoffs (`pipe_takeoff`,
`cable_takeoff`) - quantities for a plant job, the vertical track D's Plant 3D
readers join later. SECTION 26's four readers (`drawing_understand`,
`drawing_scale_check`, `drawing_diff`, `drawing_topology_check`) stay in
`core`: understanding, comparing and checking a drawing is not a vertical.
Lean gains `drawing_understand` and reaches 65.

v1.7.0 adds `drawing_verify_requirements` to SECTION 26 (core) and to lean,
which reaches 66 (56 with TOOL_PACKS=core).

v1.8.0 (1.8-12) adds `entity_modify_where` (core) to lean: 67 (57 with
TOOL_PACKS=core).

v1.8.0 (1.8-19) adds `mech_part_revise` to the `mech` pack (15 tools); it is
not a lean tool, so lean is unchanged.
"""

from __future__ import annotations

import logging

import pytest
import pytest_asyncio

import config
import server

PID_TOOLS = {
    "pid_symbol_list",
    "pid_symbol_insert",
    "pid_line_draw",
    "pid_tag_parse",
    "pid_graph",
    "pid_instrument_index",
    "pid_line_list",
    "pid_equipment_list",
    "pid_from_spec",
    "pid_project",  # 1.8-21
}

STYLE_TOOLS = {
    "dimstyle_list",
    "dimstyle_create",
    "dimstyle_modify",
    "dimstyle_set_current",
    "textstyle_list",
    "textstyle_create",
    "textstyle_set_current",
    "mleaderstyle_list",
    "mleaderstyle_create",
    "drawing_apply_standard",
}

PAGE_SETUP_TOOLS = {
    "page_setup_list",
    "page_setup_apply",
    "plot_style_list",
    "batch_plot",
    "drawing_template_list",
    "drawing_template_save",
}

SETTINGS_TOOLS = {
    "document_list",
    "document_activate",
    "document_close",
    "layer_state_save",
    "layer_state_restore",
    "layer_state_list",
    "layer_state_delete",
    "view_named_save",
    "view_named_restore",
    "view_named_list",
    "ucs_list",
    "ucs_set",
    "ucs_restore",
    "system_launch",
    "system_preferences_get",
    "system_preferences_set",
    "drawing_properties_get",
    "drawing_properties_set",
    "system_variable_describe",
    "user_pick_point",
    "user_select",
    "system_prompt_message",
}

MECH_TOOLS = {
    "mech_part_draw",
    "mech_view_add",
    "mech_dimension_part",
    "mech_hole_pattern",
    "mech_part_from_spec",
    "mech_part_inspect",
    "mech_part_revise",
    "nest_parts",
    "std_part_list",
    "std_part_insert",
    "std_feature_draw",
    "surface_texture",
    "weld_symbol",
    "centre_marks",
    "section_line",
    "hatch_material",
}

SHEET_TOOLS = {
    "sheet_frame",
    "titleblock_apply",
    "revision_add",
    "bom_extract",
    "bom_table",
    "balloon_add",
    "data_extract",
    "xref_attach",
    "xref_manage",
    "image_attach",
    "drawing_export_dwg",
}

ARCH_TOOLS = {
    "arch_wall",
    "arch_opening",
    "arch_stair",
    "arch_room",
    "arch_rooms_detect",
    "arch_schedule",
    "arch_grid",
    "arch_symbol",
    "arch_catalogue_list",
    "arch_catalogue_insert",
    "arch_dimension_chains",
    "arch_plan_from_spec",
}

UNDERSTAND_TOOLS = {
    "drawing_understand",
    "drawing_scale_check",
    "drawing_diff",
    "drawing_topology_check",
    "drawing_verify_requirements",
}

PLANT_TOOLS = {
    "pipe_takeoff",
    "cable_takeoff",
}

LEAN_UNDERSTAND_ESSENTIALS = {"drawing_understand", "drawing_verify_requirements"}

LEAN_ARCH_ESSENTIALS = {
    "arch_wall",
    "arch_opening",
    "arch_room",
    "arch_plan_from_spec",
}

LEAN_MECH_ESSENTIALS = {
    "mech_part_draw",
    "mech_view_add",
    "mech_dimension_part",
    "sheet_frame",
    "titleblock_apply",
}

LEAN_SETTINGS_ESSENTIALS = {
    "drawing_apply_standard",
    "page_setup_apply",
    "batch_plot",
    "dimstyle_set_current",
    "textstyle_set_current",
}

#: Declaration order - what `tool_packs["available"]` reports.
ALL_PACKS = ["core", "pid", "settings", "mech", "arch", "plant"]
#: `tool_packs["enabled"]` is sorted, which is no longer the same list.
ALL_PACKS_ENABLED = sorted(ALL_PACKS)


@pytest_asyncio.fixture(autouse=True)
async def _restore(monkeypatch):
    yield
    monkeypatch.setattr(config.settings, "tool_packs", "all")
    await server._apply_tool_profile("full")


def test_pack_registry_names_real_tools_and_only_them():
    assert server.TOOL_PACK_NAMES == ("core", "pid", "settings", "mech", "arch", "plant")
    assert server.PACK_TOOL_NAMES["pid"] == frozenset(PID_TOOLS)
    assert server.PACK_TOOL_NAMES["mech"] == frozenset(MECH_TOOLS)
    assert server.PACK_TOOL_NAMES["settings"] == frozenset(SETTINGS_TOOLS)
    assert server.PACK_TOOL_NAMES["arch"] == frozenset(ARCH_TOOLS)
    assert server.PACK_TOOL_NAMES["plant"] == frozenset(PLANT_TOOLS)
    assert len(SETTINGS_TOOLS) == 22
    assert len(MECH_TOOLS) == 16  # + mech_part_revise (1.8-19), nest_parts (1.8.1)
    assert len(ARCH_TOOLS) == 12
    assert len(PLANT_TOOLS) == 2
    assert not (server.PACK_TOOL_NAMES["settings"] & server.PACK_TOOL_NAMES["pid"])
    assert not (server.PACK_TOOL_NAMES["mech"] & server.PACK_TOOL_NAMES["pid"])
    assert not (server.PACK_TOOL_NAMES["mech"] & server.PACK_TOOL_NAMES["settings"])
    for pack in ("pid", "settings", "mech"):
        assert not (server.PACK_TOOL_NAMES["arch"] & server.PACK_TOOL_NAMES[pack]), pack
    for pack in ("pid", "settings", "mech", "arch"):
        assert not (server.PACK_TOOL_NAMES["plant"] & server.PACK_TOOL_NAMES[pack]), pack
    assert not (UNDERSTAND_TOOLS & set().union(*server.PACK_TOOL_NAMES.values())), (
        "SECTION 26 reads any drawing: core, not a vertical pack"
    )
    assert not (SHEET_TOOLS & set().union(*server.PACK_TOOL_NAMES.values())), (
        "SECTION 24 is core drafting, not a vertical pack"
    )


@pytest.mark.asyncio
async def test_every_pack_member_is_a_registered_tool():
    registered = {tool.name for tool in await server._registered_tools()}
    for pack, names in server.PACK_TOOL_NAMES.items():
        missing = names - registered
        assert not missing, f"pack {pack!r} names unregistered tools: {sorted(missing)}"


@pytest.mark.asyncio
async def test_core_only_hides_pid_and_settings_but_keeps_styles_and_page_setup(monkeypatch):
    monkeypatch.setattr(config.settings, "tool_packs", "core")
    info = await server._apply_tool_profile("full")
    disabled = set(info["disabled_tools"])
    assert PID_TOOLS <= disabled
    assert SETTINGS_TOOLS <= disabled
    assert MECH_TOOLS <= disabled
    assert ARCH_TOOLS <= disabled
    assert PLANT_TOOLS <= disabled
    assert not (SHEET_TOOLS & disabled)
    assert not (UNDERSTAND_TOOLS & disabled), "the readers of SECTION 26 are core"
    assert not (STYLE_TOOLS & disabled), "styles are core drafting essentials"
    assert not (PAGE_SETUP_TOOLS & disabled), "page setup and templates are core"
    assert "block_define" not in disabled and "entity_set_xdata" not in disabled
    assert info["tool_packs"] == {"enabled": ["core"], "available": ALL_PACKS, "ignored": []}


@pytest.mark.asyncio
async def test_settings_pack_alone_keeps_pid_hidden(monkeypatch):
    monkeypatch.setattr(config.settings, "tool_packs", "settings")
    info = await server._apply_tool_profile("full")
    disabled = set(info["disabled_tools"])
    assert PID_TOOLS <= disabled
    assert not (SETTINGS_TOOLS & disabled)
    assert info["tool_packs"]["enabled"] == ["core", "settings"]


@pytest.mark.asyncio
async def test_the_plant_pack_alone_adds_the_takeoffs_to_core(monkeypatch):
    monkeypatch.setattr(config.settings, "tool_packs", "plant")
    info = await server._apply_tool_profile("full")
    disabled = set(info["disabled_tools"])
    assert not (PLANT_TOOLS & disabled)
    assert not (UNDERSTAND_TOOLS & disabled)
    assert PID_TOOLS <= disabled and ARCH_TOOLS <= disabled
    assert info["tool_packs"]["enabled"] == ["core", "plant"]


@pytest.mark.asyncio
async def test_all_is_the_default_and_enables_every_pack(monkeypatch):
    monkeypatch.setattr(config.settings, "tool_packs", "all")
    info = await server._apply_tool_profile("full")
    disabled = set(info["disabled_tools"])
    assert not ((PID_TOOLS | SETTINGS_TOOLS | MECH_TOOLS | ARCH_TOOLS | PLANT_TOOLS) & disabled)
    assert info["tool_packs"]["enabled"] == ALL_PACKS_ENABLED


@pytest.mark.asyncio
async def test_unknown_pack_is_ignored_with_a_warning_and_core_cannot_be_dropped(
    monkeypatch, caplog
):
    monkeypatch.setattr(config.settings, "tool_packs", "pid,mech3000")
    with caplog.at_level(logging.WARNING, logger="autocad_mcp"):
        info = await server._apply_tool_profile("full")
    assert info["tool_packs"] == {
        "enabled": ["core", "pid"],
        "available": ALL_PACKS,
        "ignored": ["mech3000"],
    }
    assert "mech3000" in caplog.text


@pytest.mark.asyncio
async def test_lean_intersects_with_packs(monkeypatch):
    assert {"pid_symbol_insert", "pid_line_draw", "pid_graph"} <= server.LEAN_TOOL_NAMES
    monkeypatch.setattr(config.settings, "tool_packs", "core")
    info = await server._apply_tool_profile("lean")
    assert "pid_graph" in info["disabled_tools"]
    assert "entity_create_line" not in info["disabled_tools"]


@pytest.mark.asyncio
async def test_lean_carries_the_five_settings_essentials_and_nothing_from_the_settings_pack(
    monkeypatch,
):
    """Spec §8.2: lean = 66 (55 + the five mechanical/sheet essentials + track
    F's four architectural ones + track H's `drawing_understand` + 1.7.0's
    `drawing_verify_requirements`). The five
    settings essentials and `drawing_understand` are core-pack tools, so
    `TOOL_PACKS=core` leaves them on a lean surface; no environment tool and no
    takeoff is lean."""
    assert LEAN_SETTINGS_ESSENTIALS <= server.LEAN_TOOL_NAMES
    assert LEAN_MECH_ESSENTIALS <= server.LEAN_TOOL_NAMES
    assert LEAN_ARCH_ESSENTIALS <= server.LEAN_TOOL_NAMES
    assert server.LEAN_TOOL_NAMES & ARCH_TOOLS == LEAN_ARCH_ESSENTIALS
    assert server.LEAN_TOOL_NAMES & UNDERSTAND_TOOLS == LEAN_UNDERSTAND_ESSENTIALS
    assert not (PLANT_TOOLS & server.LEAN_TOOL_NAMES)
    assert not (SETTINGS_TOOLS & server.LEAN_TOOL_NAMES)
    assert len(server.LEAN_TOOL_NAMES) == 67  # + entity_modify_where (1.8-12)
    monkeypatch.setattr(config.settings, "tool_packs", "core")
    info = await server._apply_tool_profile("lean")
    disabled = set(info["disabled_tools"])
    assert not (LEAN_SETTINGS_ESSENTIALS & disabled)
    assert not ({"sheet_frame", "titleblock_apply"} & disabled), "sheet tools are core"
    assert "drawing_understand" not in disabled, "the one-call report is core"
    assert info["enabled_count"] == 67 - 10, (
        "lean minus the three pid, three mech and four arch tools"
    )


@pytest.mark.asyncio
async def test_the_three_track_e_sections_file_under_their_own_groups():
    """Pack, group and SECTION are the same list, so `system_about` and
    `docs/tool-inventory.json` describe the surface the packs gate."""
    groups = await server._tool_groups()
    assert set(groups["styles"]) == STYLE_TOOLS
    assert set(groups["page_setup"]) == PAGE_SETUP_TOOLS
    assert set(groups["environment"]) == SETTINGS_TOOLS
    assert set(groups["mechanical"]) == MECH_TOOLS
    assert set(groups["sheet"]) == SHEET_TOOLS
    assert set(groups["architecture"]) == ARCH_TOOLS
    assert set(groups["understanding"]) == UNDERSTAND_TOOLS
    assert set(groups["plant"]) == PLANT_TOOLS
    assert len(groups) == 28


@pytest.mark.asyncio
async def test_system_about_reports_packs():
    from fastmcp import Client

    async with Client(server.mcp) as client:
        about = (await client.call_tool("system_about", {})).structured_content
    assert about["tool_packs"]["available"] == ALL_PACKS


# ── backlog W4-T18-02 / -03 / -04 / -05 (1.7.0 triage, Task 8) ──────────────

#: The tag every member of a pack carries on its @mcp.tool; the registry, not a
#: hand-copied set, is what a pack is checked against.
PACK_TAG = {
    "pid": "pid",
    "settings": "environment",
    "mech": "mech",
    "arch": "arch",
    "plant": "plant",
}


@pytest.mark.asyncio
async def test_every_pack_equals_the_registered_tools_carrying_its_tag():
    """W4-T18-05 — RED: the pack sets were compared with hand-copied sets, and
    the registry check ran one direction only: a new tool tagged `pid` but left
    out of PACK_TOOL_NAMES stayed advertised under TOOL_PACKS=core."""
    tools = await server._registered_tools()
    assert set(PACK_TAG) == set(server.PACK_TOOL_NAMES)
    for pack, tag in PACK_TAG.items():
        tagged = {tool.name for tool in tools if tag in (tool.tags or set())}
        assert tagged == server.PACK_TOOL_NAMES[pack], pack


@pytest.mark.asyncio
async def test_an_unknown_entry_beside_all_is_reported(monkeypatch, caplog):
    """W4-T18-03 — RED: TOOL_PACKS=all,mech3000 dropped the typo silently."""
    monkeypatch.setattr(config.settings, "tool_packs", "all,mech3000")
    with caplog.at_level(logging.WARNING, logger="autocad_mcp"):
        info = await server._apply_tool_profile("full")
    assert info["tool_packs"]["enabled"] == ALL_PACKS_ENABLED
    assert info["tool_packs"]["ignored"] == ["mech3000"]
    assert "mech3000" in caplog.text


@pytest.mark.asyncio
async def test_one_apply_warns_once_per_unknown_entry(monkeypatch, caplog):
    """W4-T18-04 — RED: one apply resolved TOOL_PACKS twice, so 'core,foo,foo'
    logged four warnings and reported ignored ['foo', 'foo']."""
    monkeypatch.setattr(config.settings, "tool_packs", "core,foo,foo")
    with caplog.at_level(logging.WARNING, logger="autocad_mcp"):
        info = await server._apply_tool_profile("full")
    assert info["tool_packs"]["ignored"] == ["foo"]
    warnings = [r for r in caplog.records if "Unknown TOOL_PACKS" in r.getMessage()]
    assert len(warnings) == 1


def test_the_lean_count_in_the_comments_is_the_lean_set():
    """W4-T18-02 — RED: config.py, .env.example and server.py still said ~47 /
    47 lean tools while LEAN_TOOL_NAMES holds 65."""
    import re
    from pathlib import Path

    root = Path(server.__file__).parent
    for name in ("config.py", ".env.example", "server.py"):
        text = (root / name).read_text(encoding="utf-8")
        counts = [int(n) for n in re.findall(r"(\d+)-tool drafting/inspection", text)]
        assert counts == [len(server.LEAN_TOOL_NAMES)], (name, counts)
