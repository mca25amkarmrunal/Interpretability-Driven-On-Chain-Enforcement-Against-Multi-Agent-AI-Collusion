import copy

import pytest

from market.experiment import load_config


@pytest.fixture(scope="session")
def _cfg():
    return load_config()


@pytest.fixture()
def cfg(_cfg):
    return copy.deepcopy(_cfg)
