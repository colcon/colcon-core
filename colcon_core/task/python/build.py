# Copyright 2016-2018 Dirk Thomas
# Licensed under the Apache License, Version 2.0

"""Build Python packages and install them into the workspace."""

from configparser import ConfigParser
import os
from pathlib import Path
import shutil
from string import Template
from subprocess import CalledProcessError
from tempfile import TemporaryDirectory

from colcon_core.environment import create_environment_hooks
from colcon_core.environment import create_environment_scripts
from colcon_core.event.output import StderrLine
from colcon_core.event.output import StdoutLine
from colcon_core.logging import colcon_logger
from colcon_core.plugin_system import satisfies_version
from colcon_core.python_project.hook_caller_decorator \
    import get_decorated_hook_caller
from colcon_core.python_project.wheel import install_wheel
from colcon_core.shell import get_command_environment
from colcon_core.task import TaskExtensionPoint
from colcon_core.task.python import get_data_files_mapping
from colcon_core.task.python import get_setup_data

logger = colcon_logger.getChild(__name__)


def _get_script_dir(path, install_base, symlink_install):
    setup_cfg = path / 'setup.cfg'
    if not setup_cfg.is_file():
        return None
    parser = ConfigParser()
    with setup_cfg.open(encoding='utf-8') as stream:
        parser.read_file(stream)

    if symlink_install:
        section, option = 'develop', 'script_dir'
    else:
        section, option = 'install', 'install_scripts'
    value = parser.get(section, option.replace('_', '-'), fallback=None)
    if value is None:
        value = parser.get(section, option, fallback=None)
    if value:
        return Template(value).safe_substitute(base=str(install_base))
    return None


def _copy_project(source, destination, output_paths):
    # Setuptools can write build products and egg-info into its working tree.
    # Keep those writes in build space, even when building from a workspace
    # whose root is also the Python package's root.
    excluded = {destination.parent, *output_paths}
    for output in output_paths:
        if source not in output.parents:
            continue
        for parent in output.parents:
            if parent == source:
                break
            if (parent / 'COLCON_IGNORE').is_file():
                excluded.add(parent)
                break

    def ignore(directory, names):
        return [name for name in names if Path(directory) / name in excluded]

    shutil.copytree(
        str(source), str(destination), symlinks=True, ignore=ignore)


class PythonBuildTask(TaskExtensionPoint):
    """Build Python packages."""

    def __init__(self):  # noqa: D107
        super().__init__()
        satisfies_version(TaskExtensionPoint.EXTENSION_POINT_VERSION, '^1.0')

    async def build(self, *, additional_hooks=None):  # noqa: D102
        pkg = self.context.pkg
        args = self.context.args
        source = Path(args.path).resolve()
        build_base = Path(args.build_base).resolve()
        install_base = Path(args.install_base).resolve()

        logger.info(f"Building Python package in '{args.path}'")

        try:
            env = await get_command_environment(
                'setup_py', args.build_base, self.context.dependencies)
        except RuntimeError as e:
            logger.error(str(e))
            return 1

        script_dir = _get_script_dir(
            source, install_base, args.symlink_install)
        # Colcon provides the dependency environment for the backend.
        build_base.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=str(build_base)) as work_dir:
            work_dir = Path(work_dir)
            project_path = work_dir / 'source'
            _copy_project(source, project_path, (build_base, install_base))
            caller = get_decorated_hook_caller(
                pkg, project_path=project_path, env=env,
                stdout_callback=self._stdout_callback,
                stderr_callback=self._stderr_callback)
            try:
                wheel_name = await caller.call_hook(
                    'build_wheel', wheel_directory=str(work_dir))
            except CalledProcessError as e:
                return e.returncode

            source_file = None
            if args.symlink_install:
                source_file = _get_source_locator(
                    source, get_setup_data(pkg, env))
            self._remove_legacy_install(build_base, install_base)
            install_wheel(
                work_dir / wheel_name, install_base,
                script_dir_override=script_dir, source_file=source_file)

        hooks = create_environment_hooks(args.install_base, pkg.name)
        create_environment_scripts(
            pkg, args, default_hooks=hooks, additional_hooks=additional_hooks)

    def _stdout_callback(self, line):
        self.context.put_event_into_queue(StdoutLine(line))

    def _stderr_callback(self, line):
        self.context.put_event_into_queue(StderrLine(line))

    @staticmethod
    def _remove_legacy_install(build_base, install_base):
        # Older builds recorded installed files outside the distribution's
        # metadata, including data files and ROS libexec scripts.
        record = build_base / 'install.log'
        if record.is_file():
            for entry in record.read_text().splitlines():
                path = Path(entry)
                parent = path.parent.resolve()
                if parent == install_base or install_base in parent.parents:
                    if path.is_symlink() or path.is_file():
                        path.unlink()
            record.unlink()

        # The old develop command linked data through the package's build
        # directory and did not record those links in its egg metadata.
        setup_link = build_base / 'setup.py'
        if setup_link.is_symlink():
            for path in install_base.rglob('*'):
                if not path.is_symlink():
                    continue
                target = Path(os.path.abspath(path.parent / os.readlink(path)))
                if build_base in target.parents:
                    path.unlink()
            setup_link.unlink()


def _get_source_locator(source, setup_data):
    # Use the wheel to decide what to install, and use setup metadata to
    # locate the original package files for --symlink-install.
    package_dir = setup_data.get('package_dir') or {}
    packages = {Path(*name.split('.')) for name in
                setup_data.get('packages') or ()}
    modules = {Path(*name.split('.')).with_suffix('.py') for name in
               setup_data.get('py_modules') or ()}
    data = {}
    for entry in setup_data.get('data_files') or ():
        data.update({
            Path(destination): source / name
            for name, destination in get_data_files_mapping([entry]).items()
        })

    def find_source(scheme, file):
        if scheme == 'data':
            return data.get(file)
        if scheme not in ('purelib', 'platlib'):
            return None
        if file in modules:
            return source / package_dir.get('', '') / file
        for package in file.parents:
            if package not in packages:
                continue
            for parent in (package, *package.parents):
                key = '.'.join(parent.parts)
                if key in package_dir:
                    return (source / package_dir[key] /
                            file.relative_to(parent))
            return source / file
        return None

    return find_source
