"""Deterministic seeded RNG utilities for reproducible simulation and replay."""
from __future__ import annotations

import hashlib

import numpy as np


def derive_seed(base_seed: int, *tags: str | int) -> int:
    """Derive a deterministic 64-bit unsigned integer seed from base_seed and tags."""
    payload = "|".join([str(base_seed), *(str(t) for t in tags)]).encode("utf-8")
    digest = hashlib.sha256(payload).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=False)


def make_rng(seed: int) -> np.random.Generator:
    """Create a deterministic NumPy Generator seeded with an integer seed."""
    return np.random.Generator(np.random.PCG64(seed))
