"""Shared test setup: no test sees this machine's local settings."""
import pytest

from hfd import alpaca as AL
from hfd import eia_api


@pytest.fixture(autouse=True)
def no_local_keys_file(monkeypatch, tmp_path):
    """Point the keys-file setting at a file that does not exist, so a local alpaca_keys_path.txt (and the
    keys it names) never reaches a test. The EIA key is hidden too: not in this process's environment, and
    the registry lookup of hfd.eia_api finds nothing."""
    monkeypatch.setattr(AL, "KEYS_PATH_FILE", tmp_path / "no_alpaca_keys_path.txt")
    monkeypatch.delenv(eia_api.KEY_VAR, raising=False)
    monkeypatch.setattr(eia_api, "USER_ENV", lambda name: None)
