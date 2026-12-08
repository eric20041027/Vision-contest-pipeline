"""Integration tests run against REAL datasets under MLVERIFY_REALDATA_ROOT; they skip when absent.

The unit-test autouse fixture redirects MLVERIFY_DATA_ROOT / MLVERIFY_CONFIGS_ROOT to tmp dirs, so
these tests pass explicit roots instead of relying on the environment the CLI would see.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from mlverify.core.legacy import DATA_ROOT_RENAMED
from mlverify.core.paths import default_data_root


@pytest.fixture(scope="session")
def real_roots():
    given = os.environ.get("MLVERIFY_REALDATA_ROOT")
    data = Path(given) if given else default_data_root()
    old = DATA_ROOT_RENAMED.get(data.name)
    if not given and old is not None and not data.exists() and data.with_name(old).is_dir():
        # The default was renamed and this machine still has the old directory: say so,
        # instead of every test skipping with "absent".
        pytest.skip(
            f"real data is still under {data.with_name(old)}: move it to {data} or set "
            "MLVERIFY_REALDATA_ROOT"
        )
    configs = Path(
        os.environ.get("MLVERIFY_REALDATA_CONFIGS", Path(__file__).resolve().parents[2] / "configs")
    )
    return SimpleNamespace(data=data, configs=configs)
