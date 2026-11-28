from pag import paginate

def test_paginate():
    assert paginate([1, 2, 3, 4, 5], 1, 3) == [1, 2, 3]
