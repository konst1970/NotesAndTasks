"""Normalization must preserve multiset facts without UUID-dependent row order."""

from uuid import UUID

import pytest

from tests.test_cli_equivalence import normalized_state


SOURCE, FOREIGN = str(UUID(int=1)), str(UUID(int=2))
STAMP = "2026-12-10T12:00:00+00:00"


def task(identifier, title):
    return (str(UUID(int=identifier)), SOURCE, title, "", "MEDIUM", "TODO", None, STAMP, STAMP, None)


def test_multiple_generated_ids_cannot_make_equivalent_state_depend_on_random_order():
    first = {"notes": [], "tasks": [task(1000, "Review literature"), task(1001, "Prepare results")]}
    second = {"notes": [], "tasks": [task(2000, "Prepare results"), task(2001, "Review literature")]}
    assert normalized_state(first, {SOURCE}) == normalized_state(second, {SOURCE})


@pytest.mark.parametrize("column,value", [(1, FOREIGN), (2, "Incorrect title"), (3, "Unintended description"),
    (4, "HIGH"), (5, "DONE"), (6, "2026-12-15"), (9, STAMP)])
def test_state_normalization_keeps_each_domain_field_difference_visible(column, value):
    original = {"notes": [], "tasks": [task(1000, "Review literature")]}
    changed = list(original["tasks"][0])
    changed[column] = value
    actual = {"notes": [], "tasks": [tuple(changed)]}
    assert normalized_state(original, {SOURCE, FOREIGN}) != normalized_state(actual, {SOURCE, FOREIGN})


def test_state_normalization_does_not_hide_duplicate_generated_records():
    original = {"notes": [], "tasks": [task(1000, "Review literature")]}
    duplicate = {"notes": [], "tasks": [task(1000, "Review literature"), task(1001, "Review literature")]}
    assert normalized_state(original, {SOURCE}) != normalized_state(duplicate, {SOURCE})
