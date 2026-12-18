"""Environment for background child processes (index builds, Deck Generator workers).

numpy's BLAS starts one thread per *host* core. In a CPU-quota container (Docker ``--cpus``,
some LXC setups) that oversubscribes the quota and throttles the process heavily: generating
five decks took 12 s instead of 2 s with a 2-CPU quota on a 24-core host. The work in these
processes is dominated by matrix-vector products that gain nothing from BLAS threads, so they run
single-threaded unless the administrator sets the variables explicitly.
"""
from __future__ import annotations

import os
from typing import Dict

SINGLE_THREAD = {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
                 "NUMEXPR_NUM_THREADS": "1"}


def child_env(**extra: str) -> Dict[str, str]:
    env = dict(os.environ)
    for key, value in SINGLE_THREAD.items():
        env.setdefault(key, value)
    env.update(extra)
    return env
