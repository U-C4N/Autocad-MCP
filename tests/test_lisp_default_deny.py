"""#23: the LISP read tier refuses by default.

Up to 1.8.1 a form outside the read tier fell through to the 1.7 denylist, so
everything that list did not name ran under the default ``LISP_POLICY=read``:
``open`` / ``write-char`` on a file, the Windows registry, ``setenv`` /
``setcfg`` and any function the walk did not know. Now the default refuses
every verdict that is not READ (reason ``outside_read_tier``);
``LISP_POLICY=denylist`` keeps 1.7's behaviour for whoever needs it.
"""

from __future__ import annotations

import pytest

from security_lisp import (
    NEVER,
    READ,
    UNCLASSIFIED,
    WRITE,
    LispPolicyRefusedError,
    assess,
    check_expression,
)

#: The #23 forms: each one ran under the default policy before the fix.
ISSUE_23_FORMS: tuple[str, ...] = (
    '(open "c:/x.txt" "w")',
    "(close f)",
    "(read-line f)",
    "(read-char f)",
    '(write-line "x" f)',
    "(write-char 65 f)",
    '(vl-registry-read "HKEY_CURRENT_USER\\\\X" "v")',
    '(vl-registry-write "HKEY_CURRENT_USER\\\\X" "v" "1")',
    '(vl-registry-delete "HKEY_CURRENT_USER\\\\X")',
    '(setenv "X" "1")',
    '(setcfg "AppData/X" "1")',
    "(my-func 1)",
    '(princ "x" f)',
    '(prin1 "x" f)',
    '(print "x" f)',
)

#: Still pass the default policy.
STILL_READ: tuple[str, ...] = (
    '(getvar "CLAYER")',
    "(princ)",
    '(princ "done")',
    '(prin1 (getvar "CLAYER"))',
)

#: Refused under LISP_POLICY=denylist too: 1.7 denylist patterns.
DENYLISTED = {"(read-line f)", '(write-line "x" f)'}


def _refused(expression: str, policy: str = "read") -> LispPolicyRefusedError:
    with pytest.raises(LispPolicyRefusedError) as raised:
        check_expression(expression, policy)
    return raised.value


@pytest.mark.parametrize("expression", ISSUE_23_FORMS)
def test_the_default_policy_refuses_every_issue_23_form(expression):
    refusal = _refused(expression)
    assert refusal.policy == "lisp_allowlist"
    assert refusal.tier_needed in (NEVER, WRITE, UNCLASSIFIED), refusal.fields()
    assert refusal.reason in ("never_runs", "outside_read_tier"), refusal.fields()
    assert refusal.line == 1 and refusal.column >= 1


@pytest.mark.parametrize("expression", ISSUE_23_FORMS)
def test_the_default_check_is_the_read_policy(expression):
    with pytest.raises(LispPolicyRefusedError):
        check_expression(expression)


@pytest.mark.parametrize("expression", STILL_READ)
def test_read_forms_still_pass_the_default(expression):
    assert assess(expression).tier == READ
    assert check_expression(expression) == expression


@pytest.mark.parametrize(
    "expression, symbol",
    [
        ('(open "c:/x.txt" "w")', "open"),
        ("(close f)", "close"),
        ("(read-line f)", "read-line"),
        ("(read-char f)", "read-char"),
        ('(write-line "x" f)', "write-line"),
        ("(write-char 65 f)", "write-char"),
    ],
)
def test_file_functions_never_run(expression, symbol):
    refusal = _refused(expression)
    assert refusal.reason == "never_runs" and refusal.tier_needed == NEVER
    assert refusal.symbol == symbol
    assert "touches a file" in str(refusal)


@pytest.mark.parametrize(
    "expression",
    [
        '(vl-registry-read "HKEY_CURRENT_USER\\\\X" "v")',
        '(vl-registry-write "HKEY_CURRENT_USER\\\\X" "v" "1")',
        '(vl-registry-delete "HKEY_CURRENT_USER\\\\X")',
    ],
)
def test_registry_functions_never_run(expression):
    refusal = _refused(expression)
    assert refusal.reason == "never_runs" and refusal.tier_needed == NEVER
    assert "reads or writes the Windows registry" in str(refusal)


@pytest.mark.parametrize(
    "expression, symbol, tier",
    [
        ('(setenv "X" "1")', "setenv", WRITE),
        ('(setcfg "AppData/X" "1")', "setcfg", WRITE),
        ("(my-func 1)", "my-func", UNCLASSIFIED),
    ],
)
def test_outside_the_read_tier_is_refused_not_passed_to_the_denylist(expression, symbol, tier):
    refusal = _refused(expression)
    assert refusal.reason == "outside_read_tier"
    assert refusal.symbol == symbol and refusal.tier_needed == tier
    assert "LISP_POLICY=denylist" in str(refusal)
    assert "1.7" in str(refusal)


@pytest.mark.parametrize("name", ["princ", "prin1", "print"])
def test_a_print_with_a_file_handle_never_runs(name):
    refusal = _refused(f'({name} "x" f)')
    assert refusal.reason == "never_runs" and refusal.tier_needed == NEVER
    assert refusal.symbol == name
    assert "writes to a file handle" in str(refusal)


@pytest.mark.parametrize("name", ["princ", "prin1", "print"])
def test_a_print_passed_as_a_function_value_never_runs(name):
    # (mapcar 'princ strings handles) would hand princ a second argument.
    refusal = _refused(f"(mapcar '{name} '(\"a\") (list f))")
    assert refusal.tier_needed == NEVER


def test_the_read_tier_keeps_its_denylist_second_pass():
    refusal = _refused("(+ 1 2) ;| command |;")
    assert refusal.reason == "denylist_second_pass"


@pytest.mark.parametrize("expression", ISSUE_23_FORMS)
def test_denylist_policy_keeps_the_1_7_behaviour(expression):
    if expression in DENYLISTED:
        refusal = _refused(expression, "denylist")
        assert refusal.reason == "denylist" and refusal.policy == "lisp_denylist"
    else:
        assert check_expression(expression, "denylist") == expression


@pytest.mark.parametrize("expression", STILL_READ)
def test_denylist_policy_runs_the_read_forms(expression):
    assert check_expression(expression, "denylist") == expression
