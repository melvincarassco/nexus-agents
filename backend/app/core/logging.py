import logging
import sys
from contextvars import ContextVar

import structlog

run_id_ctx: ContextVar[str | None] = ContextVar("run_id", default=None)
node_id_ctx: ContextVar[str | None] = ContextVar("node_id", default=None)


def _bind_context(
    _logger: structlog.types.WrappedLogger,
    _method_name: str,
    event_dict: structlog.types.EventDict,
) -> structlog.types.EventDict:
    if (run_id := run_id_ctx.get()) is not None:
        event_dict["run_id"] = run_id
    if (node_id := node_id_ctx.get()) is not None:
        event_dict["node_id"] = node_id
    return event_dict


def configure_logging(log_level: str = "INFO", json_logs: bool = False) -> None:
    processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        _bind_context,
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.JSONRenderer()
        if json_logs
        else structlog.dev.ConsoleRenderer(colors=True),
    ]
    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, log_level.upper(), logging.INFO)
        ),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)  # type: ignore[no-any-return]
