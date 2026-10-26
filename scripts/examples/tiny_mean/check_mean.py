import pytest
from mean_value import mean_value

def test_mean():
    assert mean_value([2,4,6]) == 4

def test_empty():
    with pytest.raises(ValueError):
        mean_value([])
