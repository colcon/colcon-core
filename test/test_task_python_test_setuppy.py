# Copyright 2026 Siddartha Reddy Chinthala
# Licensed under the Apache License, Version 2.0

from sys import version_info
from unittest.mock import Mock
from unittest.mock import patch

from colcon_core.package_descriptor import PackageDescriptor
from colcon_core.task import TaskContext
from colcon_core.task.python.test.setuppy_test import \
    SetuppyPythonTestingStep
import pytest

from .run_until_complete import run_until_complete


@pytest.mark.parametrize('returncode,expected', [
    (0, 0),
    (1, 1),
    # Python 3.12+ unittest exits with 5 when no tests ran; that is
    # treated as success, matching the pytest step. On older Pythons
    # exit code 5 has no such meaning and is passed through.
    (5, 0 if version_info >= (3, 12) else 5),
])
def test_setuppy_test_step_returncode(returncode, expected):
    extension = SetuppyPythonTestingStep()
    desc = PackageDescriptor('/dev/null')
    desc.name = 'pkg-name'
    desc.type = 'python'
    args = Mock()
    args.retest_until_fail = False
    args.retest_until_pass = False
    args.unittest_args = None
    args.path = '/dev/null'
    context = TaskContext(pkg=desc, args=args, dependencies=None)

    completed = Mock()
    completed.returncode = returncode

    async def fake_run(context, cmd, *, cwd, env):
        return completed

    with patch(
        'colcon_core.task.python.test.setuppy_test.run',
        new=fake_run,
    ):
        rc = run_until_complete(extension.step(context, {}, None))
    assert rc == expected
