from slicer import get_items


def test_get_items_inclusive():
    data = [10, 20, 30, 40, 50]
    result = get_items(data, 1, 3)
    # Should include indices 1, 2, and 3 → [20, 30, 40]
    assert result == [20, 30, 40], f"Expected [20, 30, 40], got {result}"
