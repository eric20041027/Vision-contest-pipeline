import logging

import pytest


@pytest.fixture
def mlverify_log(caplog, monkeypatch):
    """``setup_logging`` (any CLI test before this one) turns propagation off on the ``mlverify``
    logger; turn it back on so caplog sees the records."""
    monkeypatch.setattr(logging.getLogger("mlverify"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="mlverify")
    return caplog
