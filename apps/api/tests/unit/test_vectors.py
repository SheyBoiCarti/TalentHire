import math

import pytest

from app.integrations.ai.embeddings import validate_vector
from app.integrations.ai.errors import ProviderError


@pytest.mark.parametrize(
    "values",
    [
        [0.0, 0.0],
        [float("nan"), 1.0],
        [1.0, 2.0, 3.0],
        [True, 1.0],
        ["1", 2.0],
        [float("inf"), 2.0],
    ],
)
def test_invalid_vector_rejected(values):
    with pytest.raises(ProviderError) as error:
        validate_vector(values, 2)
    assert error.value.code == "invalid_output"
    assert not error.value.retryable


def test_vector_is_unit_length():
    assert validate_vector([3.0, 4.0], 2) == [0.6, 0.8]
    assert math.isclose(sum(x * x for x in validate_vector([1e300, 1e300], 2)), 1)


def test_huge_integer_rejected_safely():
    with pytest.raises(ProviderError, match="invalid_output"):
        validate_vector([10**1000, 1], 2)
