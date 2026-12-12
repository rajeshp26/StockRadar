"""Wiring for the durable structured debug log.

``backend/main.py`` is console-only by design: ``logging.basicConfig`` with no
``filename`` means every record goes to stdout and is gone when the process
exits. That is the right default for a container and the wrong default for
debugging, because you cannot read a log that no longer exists.

This module adds a rotating JSON-lines file sink *alongside* the existing
console output. It attaches only to the ``<LOG_NAMESPACE>.debug`` logger tree, never
touches the root logger, and never removes or replaces an existing handler, so
enabling it cannot change what any current code path prints.

It is also the only place that imports ``config``, because ``config.settings`` is
validated at import time against live Supabase credentials. Keeping that import
here is what allows ``shared.debug_trace`` to stay dependency-free.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import shutil
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from shared import debug_trace


def _handler_flag() -> str:
    """Marks a handler this module already installed, so setup stays idempotent.

    Derived from the active namespace rather than hardcoded, so two namespaces
    in one process cannot collide on the same marker attribute.
    """
    return f"_{debug_trace.namespace()}_debug_sink"

# Lives beside the stamping below so the format and the attribute it reads
# cannot drift apart.
CONSOLE_FORMAT = "%(asctime)s %(levelname)-8s [%(correlation_id)s] %(name)s %(message)s"

# ---------------------------------------------------------------------------
# Correlation id on every record
# ---------------------------------------------------------------------------
# A record factory is used rather than a logging.Filter because a filter attached
# to the root logger never runs: logger filters are consulted only in
# ``Logger.handle()``, for the logger that created the record, so records from
# any child logger reach root's handlers without passing them. ``main.py`` had
# exactly that arrangement and ``record.correlation_id`` was never set. A record
# factory runs once per record at creation instead, which makes the attribute
# total and keeps ``CONSOLE_FORMAT`` from raising KeyError.
_CORRELATION_INSTALLED = False
_previous_record_factory: Any = None


def _correlation_record_factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
    record = _previous_record_factory(*args, **kwargs)
    record.correlation_id = debug_trace.current_trace_id() or "-"
    return record


class VendorLoggerNamespaceFilter(logging.Filter):
    """Namespace a vendor logger's bare class name in emitted records.

    Some SDKs create loggers with ``logging.getLogger(self.__class__.__name__)``,
    producing bare names such as ``DuckDBClient`` instead of a hierarchy. A
    *logger* filter runs in ``Logger.handle()`` for records created by that
    logger, so rewriting ``record.name`` here happens before any formatter
    (``CONSOLE_FORMAT``, ``JsonLineFormatter``) sees it. Hierarchical names are
    left alone, which makes it safe to attach defensively.
    """

    MARKER = "_i29_vendor_namespace"

    def __init__(self, prefix: str) -> None:
        super().__init__()
        self._prefix = prefix.rstrip(".")

    def filter(self, record: logging.LogRecord) -> bool:
        if "." not in record.name:
            record.name = f"{self._prefix}.{record.name}"
        return True


def namespace_vendor_loggers(*names: str, prefix: str) -> None:
    """Attach the namespacing filter to each named bare logger, once.

    The prefix is supplied by the caller (an app-level module), keeping this
    generic module free of product names.
    """
    for name in names:
        logger = logging.getLogger(name)
        if any(getattr(f, VendorLoggerNamespaceFilter.MARKER, False) for f in logger.filters):
            continue
        filt = VendorLoggerNamespaceFilter(prefix)
        setattr(filt, VendorLoggerNamespaceFilter.MARKER, True)
        logger.addFilter(filt)


def install_correlation_stamping() -> None:
    """Stamp ``record.correlation_id`` on every record. Safe to call repeatedly."""
    global _CORRELATION_INSTALLED, _previous_record_factory
    if _CORRELATION_INSTALLED:
        return
    _previous_record_factory = logging.getLogRecordFactory()
    logging.setLogRecordFactory(_correlation_record_factory)
    _CORRELATION_INSTALLED = True


def uninstall_correlation_stamping() -> None:
    """Restore the factory that was active before installation.

    The record factory is process-global, so whatever installs it must be able to
    take it back out. Tests rely on this: a stamped factory left installed would
    otherwise silently change the shape of records in unrelated assertions.
    """
    global _CORRELATION_INSTALLED, _previous_record_factory
    if not _CORRELATION_INSTALLED:
        return
    logging.setLogRecordFactory(_previous_record_factory)
    _previous_record_factory = None
    _CORRELATION_INSTALLED = False


def _jsonable(value: Any) -> Any:
    """Coerce a payload value into something ``json.dumps`` accepts.

    Instrumented code passes Decimals (money), dates (snapshot dates) and
    sometimes sets. A formatter that raises here would turn a debug facility
    into an outage, so every failure degrades to ``str``.
    """
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime,)):
        return value.isoformat()
    if isinstance(value, (set, frozenset, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list,)):
        return [_jsonable(v) for v in value]
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


class JsonLineFormatter(logging.Formatter):
    """One JSON object per line, carrying the structured payload.

    The trace id is read from the structured payload rather than from
    ``record.correlation_id``. The record factory guarantees that attribute on
    every record, but the payload is the authoritative trace record -- it also
    holds the emitter's layer, event name and redacted fields, so reading the id
    from the same object keeps each line internally consistent.
    """

    def format(self, record: logging.LogRecord) -> str:
        payload = debug_trace.payload_of(record) or {}
        document: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "trace_id": payload.get("trace_id"),
        }
        for key, value in payload.items():
            if key == "trace_id":
                continue
            document[key] = _jsonable(value)
        if record.exc_info:
            document["exc"] = self.formatException(record.exc_info)
        return json.dumps(document, default=str)


def _resolve_log_dir(configured: str) -> Path:
    """Resolve DEBUG_LOG_DIR, anchoring a relative path to the backend package.

    Anchoring matters because schedulers and one-off scripts are started from
    different working directories; without it the same setting would scatter
    logs across the repo depending on who launched the process.
    """
    path = Path(configured)
    if path.is_absolute():
        return path
    return Path(__file__).resolve().parents[1] / path


class _ResilientRotatingFileHandler(logging.handlers.RotatingFileHandler):
    """Rotating sink that survives filesystems refusing rename (WSL DrvFs).

    ``RotatingFileHandler.doRollover`` renames the live log file. On a Windows
    drive mounted into WSL (``/mnt/c/...``) that rename raises PermissionError
    on every emit once ``maxBytes`` is reached, and logging's default error
    handler prints a traceback each time. Fall back to copy-then-truncate, which
    needs no rename of the live file, and keep logging if even that is refused.
    A debug facility must never break the process it is observing.
    """

    def doRollover(self) -> None:
        try:
            super().doRollover()
        except OSError as exc:
            self._fallback_rollover(exc)

    def _fallback_rollover(self, exc: OSError) -> None:
        log = logging.getLogger(__name__)
        log.debug("Debug log rename rollover unavailable (%s); using copy fallback", exc)
        if self.stream is not None:
            try:
                self.stream.close()
            finally:
                self.stream = None
        try:
            shutil.copyfile(self.baseFilename, f"{self.baseFilename}.1")
            self.mode = "w"
            try:
                self.stream = self._open()
            finally:
                self.mode = "a"
        except OSError as fallback_exc:
            # Last resort: keep appending in place rather than lose the sink.
            # This path must never raise: a debug facility must never break the
            # process it observes, even when neither rotation nor reopening works.
            self.mode = "a"
            try:
                self.stream = self._open()
                log.warning(
                    "Debug log rotation unavailable (%s); continuing in the same file",
                    fallback_exc,
                )
            except OSError as last_exc:
                # The file itself is unusable; drop this sink rather than raise
                # on every emit. Console logging/installed handlers are untouched.
                self.stream = None
                log.warning("Debug log sink unusable (%s); disabling it", last_exc)


def setup_debug_logging() -> None:
    """Enable tracing and, when configured, attach the rotating file sink.

    Safe to call more than once, and safe to call when the log directory cannot
    be created -- a debug facility must never be the reason the API fails to
    boot.
    """
    try:
        from config import settings
    except Exception:  # pragma: no cover - config import already fails loudly elsewhere
        return

    debug_trace.configure(
        enabled=settings.DEBUG_TRACE_ENABLED,
        namespace=settings.LOG_NAMESPACE,
        always_on_prefixes=settings.DEBUG_TRACE_ALWAYS_ON_SCOPES,
    )

    if not settings.DEBUG_LOG_ENABLED:
        return

    log_dir = _resolve_log_dir(settings.DEBUG_LOG_DIR)
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logging.getLogger(__name__).warning(
            "Debug log directory %s unavailable (%s); continuing without file sink",
            log_dir,
            exc,
        )
        return

    debug_logger = logging.getLogger(debug_trace.debug_logger_name())
    flag = _handler_flag()
    for handler in debug_logger.handlers:
        if getattr(handler, flag, False):
            return

    try:
        handler = _ResilientRotatingFileHandler(
            log_dir / settings.DEBUG_LOG_FILENAME,
            maxBytes=settings.DEBUG_LOG_MAX_BYTES,
            backupCount=settings.DEBUG_LOG_BACKUP_COUNT,
            encoding="utf-8",
        )
    except OSError as exc:
        logging.getLogger(__name__).warning(
            "Debug log file unavailable (%s); continuing without file sink", exc
        )
        return

    setattr(handler, flag, True)
    handler.setFormatter(JsonLineFormatter())
    debug_logger.addHandler(handler)
    debug_logger.setLevel(
        getattr(logging, str(settings.DEBUG_LOG_LEVEL).upper(), logging.DEBUG)
    )
    # Keep these records out of the console handler. Without this every
    # structured record would be printed twice once tracing is switched on.
    debug_logger.propagate = False
