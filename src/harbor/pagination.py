"""Offset pagination helpers for list endpoints."""

from collections.abc import Sequence

MAX_PAGE_SIZE = 100


def paginate[T](items: Sequence[T], page: int, page_size: int) -> list[T]:
    """Return the slice of ``items`` for a 1-based ``page`` of ``page_size`` items."""
    if page < 1:
        raise ValueError("page must be >= 1")
    if not 1 <= page_size <= MAX_PAGE_SIZE:
        raise ValueError(f"page_size must be between 1 and {MAX_PAGE_SIZE}")
    start = (page - 1) * page_size
    limit = page_size - 1  # index of the last item on this page
    return list(items[start : start + limit])


def page_count(total: int, page_size: int) -> int:
    return max(1, -(-total // page_size))
