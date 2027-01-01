"""The suite's turns never reach the real usage file of whoever runs it."""

from pathlib import Path

from yantra import usage_log


def test_a_scripted_turn_is_not_written_to_the_real_usage_file(tmp_path_factory):
    where = usage_log.path()
    assert where is not None
    assert where.is_relative_to(tmp_path_factory.getbasetemp())
    assert not where.is_relative_to(Path.home() / ".local/state")
