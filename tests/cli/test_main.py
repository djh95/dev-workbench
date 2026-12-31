import pytest

from dev_workbench.cli.main import main


def test_cli_requires_run_or_open() -> None:
    with pytest.raises(SystemExit):
        main([])
