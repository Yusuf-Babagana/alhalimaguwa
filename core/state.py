"""Per-request memory for the business settings row (safe across threads and workers)."""
from contextvars import ContextVar

current_settings = ContextVar("current_settings", default=None)
