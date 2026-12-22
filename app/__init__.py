"""Read-only dashboard for archived day-ahead forecasts."""

from .archive import PackageError, load_package, summary

__all__ = ["PackageError", "load_package", "summary"]
