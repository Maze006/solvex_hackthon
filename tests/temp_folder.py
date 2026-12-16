"""Keeps the tests from leaving folders behind in the computer's temp folder.

A test file that imports setUpModule gets one temp folder of its own. Everything made with
tempfile while its tests run goes in there, and it's deleted after the last one.
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import inspect_repo


def setUpModule():
    folder = Path(tempfile.mkdtemp(prefix="rb-tests-"))
    unittest.addModuleCleanup(inspect_repo.remove_tree, folder)
    patch = mock.patch.object(tempfile, "tempdir", str(folder))
    patch.start()
    unittest.addModuleCleanup(patch.stop)  # cleanups run last to first, so this one is first
