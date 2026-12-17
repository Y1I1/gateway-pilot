import pytest

from harbor.pagination import MAX_PAGE_SIZE, page_count, paginate

ITEMS = list(range(1, 11))


def test_first_page_starts_at_first_item() -> None:
    page = paginate(ITEMS, page=1, page_size=3)
    assert page[0] == 1
    assert len(page) <= 3


def test_pages_do_not_overlap() -> None:
    first = paginate(ITEMS, page=1, page_size=4)
    second = paginate(ITEMS, page=2, page_size=4)
    assert not set(first) & set(second)
    assert second[0] == 5


def test_page_past_the_end_is_empty() -> None:
    assert paginate(ITEMS, page=5, page_size=3) == []


@pytest.mark.parametrize(("page", "page_size"), [(0, 3), (1, 0), (1, MAX_PAGE_SIZE + 1)])
def test_invalid_arguments_rejected(page: int, page_size: int) -> None:
    with pytest.raises(ValueError):
        paginate(ITEMS, page=page, page_size=page_size)


@pytest.mark.parametrize(("total", "size", "expected"), [(0, 5, 1), (10, 3, 4), (10, 5, 2)])
def test_page_count(total: int, size: int, expected: int) -> None:
    assert page_count(total, size) == expected
