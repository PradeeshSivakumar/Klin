from cli import parse

def test_verbose():
    assert parse(["--verbose"]).verbose is True
    assert parse([]).verbose is False
