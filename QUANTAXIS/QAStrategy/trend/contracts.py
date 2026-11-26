"""Public error types for the trend ranking service."""


class TrendQueryError(ValueError):
    """The trend ranking request parameters are invalid."""


class TrendUnavailable(RuntimeError):
    """Trend scores are not collected/calculated yet."""
