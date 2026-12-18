# Copyright 2026 Open Source Robotics Foundation, Inc.
# Licensed under the Apache License, Version 2.0

"""Uninstallation and cleanup utilities for Python packages."""

from base64 import urlsafe_b64encode
from configparser import ConfigParser
import csv
from email import message_from_binary_file
from hashlib import sha256
from io import TextIOWrapper
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import warnings
from zipfile import ZIP_DEFLATED
from zipfile import ZipFile

from colcon_core.logging import colcon_logger
from colcon_core.python_project.distribution import _get_install_path
from colcon_core.python_project.distribution import InstalledDistribution
from distlib.scripts import ScriptMaker
from packaging.utils import canonicalize_name

logger = colcon_logger.getChild(__name__)


def remove_distributions(name, install_base):
    """
    Remove any installed distributions with the given name.

    :param str name: Name of the distribution
    :param Path install_base: Path to the base directory to uninstall from
    """
    install_base = Path(install_base).resolve()
    libdirs = {
        Path(_get_install_path('purelib', install_base)),
        Path(_get_install_path('platlib', install_base)),
    }

    dists = list(
        InstalledDistribution.discover(
            name=name,
            path=[str(d) for d in libdirs],
            prefix_path=install_base,
        )
    )
    # InstalledDistribution.discover yields all distributions found on
    # the path; filter for the target package name case-insensitively
    # with normalization.
    target_norm = canonicalize_name(name)
    dists = [
        d for d in dists
        if d.name and canonicalize_name(d.name) == target_norm
    ]

    deleted_files = []
    for dist in dists:
        libdir = dist.path.parent
        files = dist.get_installed_files()
        for file in files:
            path = Path(os.path.abspath(libdir / file))
            parent = path.parent.resolve()
            if parent != install_base and install_base not in parent.parents:
                continue
            if path.is_file() or path.is_symlink():
                logger.debug(f'Removing {path}')
                try:
                    path.unlink()
                    deleted_files.append(path)
                except OSError as e:
                    logger.warning(f"Could not remove file '{path}': {e}")

    # An old build directory may have been deleted before a rebuild, leaving
    # egg links that cannot be discovered through their metadata.
    for libdir in libdirs:
        for path in libdir.glob('*.egg-link'):
            if canonicalize_name(path.stem) == target_norm:
                try:
                    path.unlink()
                    deleted_files.append(path)
                except OSError as e:
                    logger.warning(f"Could not remove file '{path}': {e}")

    # Clean up empty parent directories recursively
    parent_dirs = set()
    for file in deleted_files:
        for parent in enumerate_parent_dirs(file, install_base):
            parent_dirs.add(parent)

    for parent in sorted(parent_dirs, reverse=True):
        try:
            parent.rmdir()
            logger.debug(f'Removing empty directory {parent}' + os.path.sep)
        except OSError:
            # Directory is not empty or cannot be removed
            pass


def enumerate_parent_dirs(file, base):
    """
    Enumerate all recursive directories under a base directory to a file.

    The base directory itself is not enumerated.

    :param Path file: The file under the base directory
    :param Path base: The base directory
    :returns: Generator of parent directories
    :rtype: Generator[Path, None, None]
    """
    try:
        rel = file.parent.relative_to(base)
    except ValueError:
        return
    for i in range(1, len(rel.parts) + 1):
        yield base.joinpath(*rel.parts[:i])


def _get_script_maker(script_dir):
    """
    Get a ScriptMaker instance.

    :param Path script_dir: Directory where scripts will be created
    :returns: ScriptMaker instance
    :rtype: ScriptMaker
    """
    sm = ScriptMaker(None, str(script_dir))
    sm.clobber = True
    sm.variants = {''}
    return sm


def write_and_record(libdir, path, lines):
    """
    Write file content to disk and compute a fully-qualified RECORD entry.

    :param Path libdir: Library directory where package is installed
    :param str/Path path: Path to file to write relative to libdir
    :param list[str] lines: Lines of text to write
    :returns: Three-element tuple constituting the file's RECORD entry
    :rtype: tuple[str, str, str]
    """
    path = libdir / path
    raw = (os.linesep.join(lines) + os.linesep).encode()
    digest = urlsafe_b64encode(sha256(raw).digest()).rstrip(b'=').decode()
    path.write_bytes(raw)
    return (
        Path(os.path.relpath(path, libdir)).as_posix(),
        f'sha256={digest}',
        f'{len(raw)}')


def install_wheel(
    wheel_path, install_base, script_dir_override=None, *, source_file=None
):
    """
    Install a wheel file under the given installation base directory.

    :param Path wheel_path: Path to the wheel file to be installed
    :param Path install_base: Path to the base directory to install under
    :param str script_dir_override: Optional path override for scripts
    :param source_file: Optional function mapping a scheme and archive path
      to the original file to symlink, or None to extract the file
    :returns: Path to the installed distribution info directory
    :rtype: Path
    :raises RuntimeError: If the wheel format is invalid or unsupported
    """
    wheel_name = wheel_path.name.split('-')
    if len(wheel_name) not in (5, 6):
        raise RuntimeError('Invalid wheel file name')
    distribution, version = wheel_name[:2]
    dist_info_dir = f'{distribution}-{version}.dist-info/'
    data_dir = f'{distribution}-{version}.data/'
    wheel_file = dist_info_dir + 'WHEEL'
    record_file = dist_info_dir + 'RECORD'
    entry_points_file = dist_info_dir + 'entry_points.txt'

    install_base = Path(install_base)
    script_dir = install_base / script_dir_override if script_dir_override \
        else Path(_get_install_path('scripts', install_base))

    with ZipFile(
        wheel_path, mode='r', compression=ZIP_DEFLATED, allowZip64=True
    ) as wf:
        with wf.open(wheel_file) as wf_mf:
            wheel_metadata = message_from_binary_file(wf_mf)

        wheel_version = wheel_metadata.get('Wheel-Version', '').split('.')
        if len(wheel_version) < 2 or wheel_version[0] != '1':
            raise RuntimeError('Wheel file is not supported')
        elif wheel_version[1] != '0':
            warnings.warn('Wheel format is newer than supported version')

        root_scheme = 'purelib' if wheel_metadata.get(
            'Root-Is-Purelib') == 'true' else 'platlib'
        libdir = Path(_get_install_path(root_scheme, install_base))

        with wf.open(record_file) as wf_rec_bin:
            with TextIOWrapper(wf_rec_bin, encoding='utf-8', newline='') as f:
                wheel_records = list(csv.reader(f))

        remove_distributions(distribution, install_base)
        records = []
        for archive_path, digest, size in wheel_records:
            if archive_path == record_file:
                continue
            info = wf.getinfo(archive_path)
            scheme, subpath = root_scheme, archive_path
            if archive_path.startswith(data_dir):
                _, scheme, subpath = archive_path.split('/', 2)
            relative = Path(subpath)
            if relative.anchor or '..' in relative.parts:
                raise RuntimeError(f'Invalid wheel path: {archive_path}')
            if scheme == 'scripts':
                with TemporaryDirectory() as script_src:
                    path = wf.extract(info, script_src)
                    maker = ScriptMaker(
                        str(Path(path).parent), str(script_dir))
                    maker.clobber = True
                    maker.force = True
                    for script in maker.make(Path(path).name):
                        records.append((_record_path(script, libdir), '', ''))
                continue
            if scheme == 'headers':
                target = install_base / 'include' / distribution / relative
            elif scheme in ('purelib', 'platlib', 'data'):
                target = _get_install_path(scheme, install_base) / relative
            else:
                raise RuntimeError(f'Invalid wheel scheme: {scheme}')

            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_symlink():
                target.unlink()
            source = source_file(scheme, relative) if source_file else None
            if source is not None and source.is_file():
                if target.exists():
                    target.unlink()
                target.symlink_to(source)
                records.append((_record_path(target, libdir), '', ''))
                continue
            with wf.open(info) as fsrc:
                with target.open('wb') as fdst:
                    shutil.copyfileobj(fsrc, fdst)
            mode = info.external_attr >> 16
            if mode:
                try:
                    target.chmod(mode)
                except OSError:
                    pass
            records.append((_record_path(target, libdir), digest, size))

        records.append(write_and_record(
            libdir,
            dist_info_dir + 'INSTALLER',
            ('colcon-core',)))

        if entry_points_file in wf.namelist():
            ep = ConfigParser()
            ep.optionxform = str
            with wf.open(entry_points_file) as wf_ep_bin:
                with TextIOWrapper(wf_ep_bin, encoding='utf-8') as wf_ep:
                    ep.read_file(wf_ep)
            maker = _get_script_maker(script_dir)
            for group in ('console_scripts', 'gui_scripts'):
                if not ep.has_section(group):
                    continue
                specs = ['%s = %s' % pair for pair in ep.items(group)]
                for script in maker.make_multiple(
                    specs, options={'gui': group == 'gui_scripts'}
                ):
                    records.append((_record_path(script, libdir), '', ''))

        records.append((record_file, '', ''))
        with (libdir / record_file).open(
            'w', encoding='utf-8', newline=''
        ) as f:
            csv.writer(f, lineterminator='\n').writerows(records)

        return libdir / dist_info_dir


def _record_path(path, libdir):
    return Path(os.path.relpath(path, start=libdir)).as_posix()
