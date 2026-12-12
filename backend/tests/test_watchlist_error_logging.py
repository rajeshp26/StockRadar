"""BE-17: watchlist route errors must use the structured logger, not stdout."""


def test_watchlist_routes_do_not_print_errors():
    source = (
        __import__("pathlib").Path(__file__).resolve().parent.parent
        / "api"
        / "watchlists.py"
    ).read_text(encoding="utf-8")
    assert 'print(f"[ERROR]' not in source
    assert 'print("[ERROR]' not in source
    assert "logger = logging.getLogger(__name__)" in source
    assert "logger.exception(" in source
