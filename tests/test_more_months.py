"""The extended timeline must be one unbroken run of months."""
import pytest

pytest.importorskip("torch")

from cassandra.ml.more_months import EXT_MONTHS, check_contiguous  # noqa: E402


def test_extended_timeline_is_contiguous():
    check_contiguous(EXT_MONTHS)
    assert EXT_MONTHS[0] == "20-10" and EXT_MONTHS[-1] == "22-03"


def test_gap_is_caught():
    with pytest.raises(ValueError):
        check_contiguous(["21-03", "21-09"])
