"""Stage 1 development checks, not application acceptance tests."""

import importlib
from pathlib import Path


def test_package_imports_from_source_tree():
    """The installed package resolves to this checkout's source package."""
    package = importlib.import_module("notesandtasks")

    expected = Path(__file__).resolve().parents[1] / "src" / "notesandtasks"
    assert Path(package.__file__).resolve().parent == expected
