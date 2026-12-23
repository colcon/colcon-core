# Copyright 2016-2018 Dirk Thomas
# Licensed under the Apache License, Version 2.0

import copy

from colcon_core.dependency_descriptor import DependencyDescriptor


def test_constructor():
    d = DependencyDescriptor('foo')
    assert d == 'foo'
    assert str(d) == 'foo'
    assert d.name == 'foo'
    assert len(d.metadata) == 0

    d = DependencyDescriptor('foo', metadata={'bar': 'baz'})
    assert d == 'foo'
    assert str(d) == 'foo'
    assert d.name == 'foo'
    assert len(d.metadata) == 1
    assert 'bar' in d.metadata
    assert d.metadata['bar'] == 'baz'

    d2 = copy.deepcopy(d)
    assert d.name == d2.name
    assert d.package_name == d2.package_name
    assert d.metadata == d2.metadata
    d.metadata['bar'] = 'baz baz'
    assert d.metadata != d2.metadata

    d_pkg = DependencyDescriptor('foo', package_name='foo-pkg')
    d_pkg_copy = copy.deepcopy(d_pkg)
    assert d_pkg_copy.name == 'foo'
    assert d_pkg_copy.package_name == 'foo-pkg'

    d_pkg_meta = DependencyDescriptor(
        'foo', metadata={'bar': 'baz'}, package_name='foo-pkg')
    d_pkg_meta_copy = copy.deepcopy(d_pkg_meta)
    assert d_pkg_meta_copy.name == 'foo'
    assert d_pkg_meta_copy.package_name == 'foo-pkg'
    assert d_pkg_meta_copy.metadata == {'bar': 'baz'}
