"""Vectorised H3 helpers that work on uint64 arrays (no Python loop)."""
from __future__ import annotations

import numpy as np

_RES_SHIFT = np.uint64(52)
_RES_MASK = np.uint64(0xF) << _RES_SHIFT


def cell_to_parent(cells: np.ndarray, res: int) -> np.ndarray:
    """Parent cell at `res` for an array of uint64 H3 cells of finer resolution.
    Bit layout per the H3 spec: resolution in bits 52-55, then 15 3-bit digits;
    digits finer than `res` are set to 7 (unused)."""
    c = np.asarray(cells, dtype=np.uint64)
    unused = np.uint64((1 << (3 * (15 - res))) - 1)
    return (c & ~_RES_MASK) | (np.uint64(res) << _RES_SHIFT) | unused


def cell_resolution(cells: np.ndarray) -> np.ndarray:
    return ((np.asarray(cells, dtype=np.uint64) & _RES_MASK) >> _RES_SHIFT).astype(np.int8)
