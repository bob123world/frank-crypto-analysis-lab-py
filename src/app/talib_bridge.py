"""Optional bridge to TA-Lib for indicators not implemented natively.

TA-Lib is an optional extra (``uv sync --extra talib``). The polars-native
expressions in ``indicators.py`` cover the hot simulation path; this bridge
exists for the long tail of exotic indicators (candlestick patterns, Hilbert
transforms, ...). Each call converts columns to numpy and back, so avoid it
inside tight optimization loops.
"""

from __future__ import annotations

import polars as pl

try:  # pragma: no cover - exercised only when the extra is installed
    import talib as _talib  # type: ignore[import-not-found]
    import talib.abstract as _talib_abstract  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
    _talib = None
    _talib_abstract = None

_INSTALL_HINT = "TA-Lib is not installed. Install the optional extra with: uv sync --extra talib"


def available() -> bool:
    """Return whether TA-Lib is importable."""

    return _talib is not None


def functions() -> list[str]:
    """List the TA-Lib function names available through this bridge."""

    if _talib is None:
        raise RuntimeError(_INSTALL_HINT)
    return sorted(_talib.get_functions())


def apply(
    df: pl.DataFrame,
    function: str,
    *input_columns: str,
    output_prefix: str | None = None,
    **params: float | int,
) -> pl.DataFrame:
    """Run a TA-Lib function on ``df`` columns and append its outputs.

    Args:
        df: Input frame (e.g. OHLC candles).
        function: TA-Lib function name, case-insensitive (``"ADX"``, ``"cdldoji"``).
        *input_columns: Columns fed to the function in order, defaulting to
            what the function declares (e.g. close, or high/low/close).
        output_prefix: Prefix for the appended columns; defaults to the
            lower-cased function name.
        **params: TA-Lib parameters such as ``timeperiod=14``.

    Returns:
        ``df`` with one appended column per TA-Lib output.
    """

    if _talib is None or _talib_abstract is None:
        raise RuntimeError(_INSTALL_HINT)

    function_factory = getattr(_talib_abstract, "Function")  # noqa: B009  # keeps pyright happy on partial stubs
    func = getattr(_talib_abstract, function.upper(), None) or function_factory(function.upper())
    info = func.info
    inputs = list(input_columns) if input_columns else _default_inputs(info, df)
    arrays = [df[c].cast(pl.Float64).to_numpy() for c in inputs]

    result = func(*arrays, **params)
    outputs = info["output_names"]
    prefix = output_prefix or function.lower()
    if len(outputs) == 1:
        result = [result]

    names = [prefix if len(outputs) == 1 else f"{prefix}_{name}" for name in outputs]
    return df.with_columns(*(pl.Series(name, values) for name, values in zip(names, result, strict=True)))


def _default_inputs(info: dict, df: pl.DataFrame) -> list[str]:
    """Map a TA-Lib function's declared price inputs to DataFrame columns."""

    declared = info["input_names"]  # e.g. {"price": "close"} or {"prices": ["high", "low", "close"]}
    columns: list[str] = []
    for value in declared.values():
        if isinstance(value, str):
            columns.append(value)
        else:
            columns.extend(value)
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise ValueError(f"TA-Lib function needs columns {columns}, missing {missing}")
    return columns
