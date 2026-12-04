from mm.evaluate import main


def test_scaffold_runs() -> None:
    assert main() == 0
