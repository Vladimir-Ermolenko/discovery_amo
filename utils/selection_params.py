from typing import Any


REQUIRED_SELECTION_PARAMS = (
    "country",
    "departure",
    "date_from",
    "date_to",
    "nights_from",
    "nights_to",
    "adults",
)


def missing_selection_params(params: dict[str, Any]) -> list[str]:
    """Required tour-selection fields that could not be parsed, in ask order."""
    return [name for name in REQUIRED_SELECTION_PARAMS if params.get(name) is None]


def selection_params_complete(params: dict[str, Any]) -> bool:
    """Whether the selection builder has every required tour parameter."""
    return not missing_selection_params(params)
