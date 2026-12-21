"""ISO 129-1 dimension tolerance helpers.

A production drawing without ±/limit callouts is not manufacturable — this was
the dossier's "biggest functional gap". These helpers turn a small, explicit
tolerance spec into the ezdxf/AutoCAD dimension-variable (DIMVAR) overrides that
render tolerances, so `dimension_linear/radius/diameter` can emit toleranced
dims on both backends.

Scope (intentionally CI-testable): explicit upper/lower deviations with
symmetric / deviation / limit / basic display modes, plus a free-form text
override. The full ISO 286 fit table (H7/g6 …) is a large authored dataset and
is deferred to a follow-up; callers can already pass the resolved deviations.
"""

from __future__ import annotations

TOL_MODES = ("none", "symmetric", "deviation", "limit", "basic")


def build_dim_override(
    tol_upper: float | None = None,
    tol_lower: float | None = None,
    tol_mode: str = "none",
    text_override: str | None = None,
) -> tuple[dict, str | None]:
    """Return ``(dimvar_override, text)`` for an ezdxf ``add_*_dim`` call.

    - ``tol_mode="symmetric"``: a single ± value (uses ``tol_upper``; ``±tol``).
    - ``tol_mode="deviation"``: distinct upper/lower deviations (e.g. +0.02/-0.01).
    - ``tol_mode="limit"``: upper/lower limits stacked instead of ± (DIMLIM).
    - ``tol_mode="basic"``: theoretically-exact (boxed) dimension, no tolerance.
    - ``tol_mode="none"``: no tolerance (default) — empty override.
    - ``text_override``: replaces the measured text ("<>" keeps the measurement).

    Raises ValueError for an unknown mode or a mode missing its required values.
    """
    mode = (tol_mode or "none").strip().lower()
    if mode not in TOL_MODES:
        raise ValueError(
            f"build_dim_override: unknown tol_mode {tol_mode!r}. Use one of {TOL_MODES}."
        )

    override: dict = {}

    if mode == "symmetric":
        if tol_upper is None:
            raise ValueError("tol_mode='symmetric' requires tol_upper (the ± value).")
        t = abs(float(tol_upper))
        override.update({"dimtol": 1, "dimlim": 0, "dimtp": t, "dimtm": t})
    elif mode == "deviation":
        if tol_upper is None or tol_lower is None:
            raise ValueError("tol_mode='deviation' requires tol_upper and tol_lower.")
        # DIMTM convention: the displayed lower deviation is -DIMTM. Callers
        # pass tol_lower as the magnitude of the minus deviation (0.01 means
        # -0.01, legacy contract); a *negative* tol_lower expresses a plus
        # lower deviation, which double-positive ISO 286 fits (e.g. p6
        # +0.035/+0.022) require.
        override.update(
            {
                "dimtol": 1,
                "dimlim": 0,
                "dimtp": float(tol_upper),
                "dimtm": float(tol_lower),
            }
        )
    elif mode == "limit":
        if tol_upper is None or tol_lower is None:
            raise ValueError("tol_mode='limit' requires tol_upper and tol_lower.")
        override.update(
            {
                "dimlim": 1,
                "dimtol": 0,
                "dimtp": float(tol_upper),
                "dimtm": float(tol_lower),
            }
        )
    elif mode == "basic":
        # Theoretically-exact dimension: a box around the text. In AutoCAD a
        # negative DIMGAP draws that box.
        override.update({"dimgap": -1.0})

    text = text_override if text_override not in (None, "") else None
    return override, text


#: The one description of ``tol_lower`` the toleranced dimension tools share (#24).
TOL_LOWER_DESCRIPTION = (
    "Lower deviation as a magnitude: 0.1 prints -0.1; a negative value puts the "
    "lower deviation above nominal (p6-style fits)."
)


#: What ezdxf's renderer reads for a DIMENSION whose style and override omit
#: DIMTDEC / DIMTZIN (``ezdxf.render.dim_base``), and the report's fallback when
#: the drawn dimension's tolerance format cannot be read.
_DEFAULT_TDEC = 2
_DEFAULT_TZIN = 0


def deviation_texts(
    tol_upper: float,
    tol_lower: float,
    decimals: int = 2,
    suppress_zeros: int = 0,
) -> tuple[str, str]:
    """Return ``(upper_text, lower_text)`` as a deviation tolerance is drawn.

    Reads DIMTP / DIMTM out of :func:`build_dim_override` - the override the
    dimension is written with - and formats them with ezdxf's tolerance rule
    (the upper value carries the sign of DIMTP, the lower the sign of -DIMTM;
    equal values draw one ``±`` value, returned for both). ``decimals`` is
    DIMTDEC and ``suppress_zeros`` DIMTZIN.
    """
    from ezdxf.render.dim_base import format_text, sign_char

    override, _ = build_dim_override(tol_upper, tol_lower, "deviation")
    upper = float(override["dimtp"])
    lower = float(override["dimtm"])

    def fmt(value: float) -> str:
        return format_text(abs(value), dimdec=decimals, dimzin=suppress_zeros)

    if upper == lower:
        text = "\u00b1" + fmt(upper)
        return text, text
    return sign_char(upper) + fmt(upper), sign_char(-lower) + fmt(lower)


def deviation_report(
    tol_upper: float | None,
    tol_lower: float | None,
    tol_mode: str,
    *,
    fit_given: bool = False,
    fmt: dict | None = None,
) -> tuple[dict | None, list[str]]:
    """Return ``(tolerance, warnings)`` for a dimension tool's result.

    ``tolerance`` is ``{mode, upper, lower, upper_text, lower_text,
    precision_source}`` in deviation mode, else None. ``fmt`` is the drawn
    dimension's effective ``{dimtdec, dimtzin}`` (``dimension_tolerance_format``):
    the texts are formatted at it and ``precision_source`` is ``"dimension"``;
    without it (unreadable) they use DIMTDEC 2 / DIMTZIN 0 and say
    ``"default"``. A negative ``tol_lower`` the caller typed (no ``fit``) is
    kept - p6-style fits need it - and warned about, because it prints a plus
    sign.
    """
    if (tol_mode or "none").strip().lower() != "deviation":
        return None, []
    if tol_upper is None or tol_lower is None:
        return None, []
    decimals, suppress_zeros, source = _DEFAULT_TDEC, _DEFAULT_TZIN, "default"
    if fmt is not None:
        try:
            decimals = int(fmt["dimtdec"])
            suppress_zeros = int(fmt["dimtzin"])
            source = "dimension"
        except (KeyError, TypeError, ValueError):
            decimals, suppress_zeros = _DEFAULT_TDEC, _DEFAULT_TZIN
    upper_text, lower_text = deviation_texts(
        tol_upper, tol_lower, decimals=decimals, suppress_zeros=suppress_zeros
    )
    tolerance = {
        "mode": "deviation",
        "upper": float(tol_upper),
        "lower": float(tol_lower),
        "upper_text": upper_text,
        "lower_text": lower_text,
        "precision_source": source,
    }
    warnings: list[str] = []
    if not fit_given and float(tol_lower) < 0:
        mag = f"{abs(float(tol_lower)):g}"
        warnings.append(
            f"tol_lower={float(tol_lower):g} prints +{mag}: both deviations lie above "
            f"nominal; pass {mag} for -{mag}."
        )
    return tolerance, warnings
