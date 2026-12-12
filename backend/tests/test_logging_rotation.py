"""The debug log sink must survive WSL/DrvFs rename failures.

On a Windows drive mounted into WSL, ``os.rename`` on an open log file raises
PermissionError. ``RotatingFileHandler.doRollover`` then leaves logging's default
error handler printing a fresh traceback on every emit. The resilient handler
falls back to copy-then-truncate and, if even that fails, keeps logging or
disables itself rather than raising into the observed code.
"""

import logging
from unittest.mock import patch

from shared.logging_setup import _ResilientRotatingFileHandler


def make_handler(log_file, **kwargs):
    return _ResilientRotatingFileHandler(
        log_file,
        maxBytes=kwargs.get("maxBytes", 100000),
        backupCount=kwargs.get("backupCount", 1),
        encoding="utf-8",
    )


def write_line(handler, message):
    record = logging.LogRecord("t", logging.INFO, __file__, 1, message, (), None)
    handler.emit(record)


def test_rename_failure_falls_back_to_copy_and_truncate(tmp_path):
    log_file = tmp_path / "debug.jsonl"
    handler = make_handler(log_file)
    try:
        write_line(handler, "first line")
        handler.flush()
        assert "first line" in log_file.read_text(encoding="utf-8")

        with patch(
            "logging.handlers.RotatingFileHandler.doRollover",
            side_effect=PermissionError("rename denied"),
        ):
            handler.doRollover()

        assert "first line" in (tmp_path / "debug.jsonl.1").read_text(encoding="utf-8")
        # Live file was reopened in write mode: prior content is gone.
        assert "first line" not in log_file.read_text(encoding="utf-8")

        write_line(handler, "second line")
        handler.flush()
        assert "second line" in log_file.read_text(encoding="utf-8")
    finally:
        handler.close()


def test_copy_failure_keeps_appending_in_place(tmp_path):
    log_file = tmp_path / "debug.jsonl"
    handler = make_handler(log_file)
    try:
        write_line(handler, "kept")
        handler.flush()

        with (
            patch(
                "logging.handlers.RotatingFileHandler.doRollover",
                side_effect=PermissionError("rename denied"),
            ),
            patch("shutil.copyfile", side_effect=PermissionError("copy denied")),
        ):
            # Must not raise even though both rotation strategies failed.
            handler.doRollover()

        assert handler.stream is not None
        write_line(handler, "still logging")
        handler.flush()
        content = log_file.read_text(encoding="utf-8")
        assert "kept" in content
        assert "still logging" in content
    finally:
        handler.close()


def test_unusable_file_disables_sink_without_raising(tmp_path):
    log_file = tmp_path / "debug.jsonl"
    handler = make_handler(log_file)
    write_line(handler, "seed")
    handler.flush()
    handler.close()

    with (
        patch(
            "logging.handlers.RotatingFileHandler.doRollover",
            side_effect=PermissionError("rename denied"),
        ),
        patch("shutil.copyfile", side_effect=PermissionError("copy denied")),
        patch.object(handler, "_open", side_effect=OSError("open denied")),
    ):
        handler.doRollover()

    # Sink disabled rather than throwing on the next emit.
    assert handler.stream is None
