from tax import calculate_tax

def test_tax():
    assert calculate_tax(100) == 10.0
