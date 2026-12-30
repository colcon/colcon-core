# Copyright 2026 Adeyemo Favour
# Licensed under the Apache License, Version 2.0

import os
from types import SimpleNamespace

from colcon_core.task.python.build import PythonBuildTask


def test_deleted_data_files(tmp_path):
    source = tmp_path / 'source'
    build = tmp_path / 'build'

    source.mkdir()
    build.mkdir()

    (source / 'setup.py').touch()

    config = source / 'config'
    config.mkdir()

    removed = config / 'removed.txt'
    retained = config / 'retained.txt'

    removed.touch()
    retained.touch()

    args = SimpleNamespace(
        path=str(source),
        build_base=str(build),
    )
    task = PythonBuildTask()

    def stage():
        data = {
            'data_files': [
                ('share/example/config', [
                    str(p.relative_to(source))
                    for p in config.glob('*.txt')
                ]),
            ],
        }
        task._symlinks_in_build(args, data)

    stage()

    stale = build / 'config' / 'removed.txt'
    valid = build / 'config' / 'retained.txt'

    assert stale.is_symlink()
    assert valid.is_symlink()

    generated = build / 'generated.txt'
    generated.touch()

    unrelated = build / 'unrelated'
    unrelated.symlink_to(tmp_path / 'missing')

    removed.unlink()

    assert stale.is_symlink()
    assert not stale.exists()

    stage()

    assert not os.path.lexists(str(stale)), \
        'stale staged data file survived'
    assert valid.is_symlink()
    assert valid.exists()
    assert generated.is_file()
    assert unrelated.is_symlink()
    assert retained.is_file()
