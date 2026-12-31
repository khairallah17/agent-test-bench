import pytest

from bench.cli import COMMANDS, main


def test_help_lists_every_command(capsys):
    with pytest.raises(SystemExit) as exit_info:
        main(["--help"])
    assert exit_info.value.code == 0
    output = capsys.readouterr().out
    for command in COMMANDS:
        assert command in output


@pytest.mark.parametrize("command", ["compare", "accept"])
def test_unfinished_commands_do_not_report_success(command):
    assert main([command]) != 0
