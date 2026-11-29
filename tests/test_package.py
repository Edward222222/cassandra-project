"""Smoke test: the package and all its sub-packages import cleanly."""
import importlib

import pytest

SUBPACKAGES = ["data", "ml", "rules", "replay", "audit", "web"]


def test_package_has_version():
    import cassandra
    assert cassandra.__version__


@pytest.mark.parametrize("name", SUBPACKAGES)
def test_subpackage_imports(name):
    assert importlib.import_module(f"cassandra.{name}")
