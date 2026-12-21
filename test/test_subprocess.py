# Copyright 2016-2018 Dirk Thomas
# Licensed under the Apache License, Version 2.0

import asyncio
import sys

from colcon_core.subprocess import check_output
from colcon_core.subprocess import new_event_loop
from colcon_core.subprocess import run
import pytest

from .run_until_complete import run_until_complete


# TODO figure out how to avoid the stderr output
@pytest.mark.skip(
    reason='Results in stderr output due to a UnicodeDecodeError for the '
           'generated coverage files')
def test_check_output():
    coroutine = check_output(
        [sys.executable, '-c', r"print('line1\nline2')"], shell=True)
    output = run_until_complete(coroutine)
    assert output.decode().splitlines() == ['line1', 'line2']


# TODO figure out how to avoid the stderr output
@pytest.mark.skip(
    reason='Results in stderr output due to a UnicodeDecodeError for the '
           'generated coverage files')
def test_run():
    # without callbacks
    coroutine = run(
        [sys.executable, '-c', r"print('line1\nline2')"], None, None)
    completed_process = run_until_complete(coroutine)
    assert completed_process.returncode == 0

    # without callbacks, with pty
    coroutine = run(
        [sys.executable, '-c', r"print('line1\nline2')"], None, None,
        use_pty=True)
    completed_process = run_until_complete(coroutine)
    assert completed_process.returncode == 0

    # with callbacks
    stdout_lines = []
    stderr_lines = []

    def stdout_callback(line):
        stdout_lines.append(line)

    def stderr_callback(line):
        stderr_lines.append(line)

    coroutine = run(
        [sys.executable, '-c', r"print('line1\nline2')"],
        stdout_callback, stderr_callback)
    completed_process = run_until_complete(coroutine)
    assert completed_process.returncode == 0
    assert stdout_lines == [b'line1\n', b'line2\n']

    # with callbacks, with pty
    stdout_lines = []
    stderr_lines = []
    coroutine = run(
        [sys.executable, '-c', r"print('line1\nline2')"],
        stdout_callback, stderr_callback, use_pty=True)
    completed_process = run_until_complete(coroutine)
    assert completed_process.returncode == 0
    assert stdout_lines == [b'line1\n', b'line2\n']


# TODO figure out why no coverage is being generated
@pytest.mark.skip(
    reason='No coverage is being generated for this test')
def test_run_cancel():
    # with callbacks, canceled
    stdout_lines = []

    def stdout_callback(line):
        stdout_lines.append(line)

    coroutine = run(
        [
            sys.executable, '-c',
            r"import time; time.sleep(1); print('line1\nline2')"],
        stdout_callback, None)
    loop = new_event_loop()
    asyncio.set_event_loop(loop)
    task = asyncio.Task(coroutine, loop=loop)
    assert task.cancel() is True
    try:
        with pytest.raises(asyncio.CancelledError):
            loop.run_until_complete(task)
    finally:
        loop.close()


def _run_collecting(code):
    # the child code writes bytes through the buffer of the streams so
    # that the raw output is the same on all platforms: writing text
    # would translate newlines to \r\n on Windows
    stdout_lines = []
    stderr_lines = []
    coroutine = run(
        [sys.executable, '-c', code],
        stdout_lines.append, stderr_lines.append, use_pty=False)
    completed_process = run_until_complete(coroutine)
    return completed_process, stdout_lines, stderr_lines


def test_run_long_stdout_line():
    # a single line well over the 64 KiB asyncio.StreamReader limit
    # used to kill the reader task and hang when output was redirected
    length = 500000
    completed_process, stdout_lines, stderr_lines = _run_collecting(
        "import sys; sys.stdout.buffer.write(b'x' * %d + b'\\n')" % length)
    assert completed_process.returncode == 0
    assert stdout_lines == [b'x' * length + b'\n']
    assert stderr_lines == []


def test_run_long_stderr_line():
    length = 500000
    completed_process, stdout_lines, stderr_lines = _run_collecting(
        "import sys; sys.stderr.buffer.write(b'y' * %d + b'\\n')" % length)
    assert completed_process.returncode == 0
    assert stdout_lines == []
    assert stderr_lines == [b'y' * length + b'\n']


def test_run_long_line_between_normal_lines():
    length = 100000
    completed_process, stdout_lines, _ = _run_collecting(
        "import sys; "
        "sys.stdout.buffer.write(b'before\\n\\n' + b'z' * %d + "
        "b'\\n' + b'after\\n')"
        % length)
    assert completed_process.returncode == 0
    assert stdout_lines == [
        b'before\n', b'\n', b'z' * length + b'\n', b'after\n']


def test_run_unterminated_final_line():
    completed_process, stdout_lines, _ = _run_collecting(
        "import sys; sys.stdout.buffer.write(b'line1\\nno newline at end')")
    assert completed_process.returncode == 0
    assert stdout_lines == [b'line1\n', b'no newline at end']


def test_run_no_output():
    completed_process, stdout_lines, stderr_lines = _run_collecting(
        'pass')
    assert completed_process.returncode == 0
    assert stdout_lines == []
    assert stderr_lines == []


def test_pipe2callback_line_lengths():
    from colcon_core.subprocess import _pipe2callback

    # lines around the chunk size and around the old 64 KiB limit
    lengths = [0, 1, 8190, 8191, 8192, 8193, 65535, 65536, 65537]
    expected = [
        bytes([ord('a') + i % 26]) * length + b'\n'
        for i, length in enumerate(lengths)]
    lines = []

    async def collect():
        stream = asyncio.StreamReader()
        stream.feed_data(b''.join(expected) + b'tail')
        stream.feed_eof()
        await _pipe2callback(stream, lines.append)

    run_until_complete(collect())
    assert lines == expected + [b'tail']


def test_pipe2callback_windows_line_endings():
    from colcon_core.subprocess import _pipe2callback

    # on Windows the raw buffer contains \r\n line endings, the \r is
    # part of the line passed to the callback
    lines = []

    async def collect():
        stream = asyncio.StreamReader()
        # split the data so that a \r\n pair crosses a chunk boundary
        stream.feed_data(b'line1\r')
        stream.feed_data(b'\nline2\r\nline3')
        stream.feed_eof()
        await _pipe2callback(stream, lines.append)

    run_until_complete(collect())
    assert lines == [b'line1\r\n', b'line2\r\n', b'line3']
