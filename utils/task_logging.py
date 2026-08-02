import functools
from collections.abc import Awaitable, Callable
from logging import Logger
from typing import ParamSpec, TypeVar

P = ParamSpec("P")
R = TypeVar("R")


def log_task_exceptions(
    logger: Logger,
) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[R | None]]]:
    """
    Log any exception escaping a background task instead of letting it bubble
    up into Starlette.

    FastAPI's BackgroundTasks re-raise into the ASGI layer, where the traceback
    is printed by uvicorn's own logger — which does not propagate to our root
    logger, so such failures never reach info.log. Wrapping every task entry
    point keeps them in our log and stops one bad payload from killing the
    caller (e.g. the per-user worker loop).
    """

    def decorator(func: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R | None]]:
        @functools.wraps(func)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R | None:
            try:
                return await func(*args, **kwargs)
            except Exception:
                logger.error(
                    f"Unhandled exception in background task {func.__name__}",
                    exc_info=True,
                )
                return None

        return wrapper

    return decorator
