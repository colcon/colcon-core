# Copyright 2026 colcon-core contributors
# Licensed under the Apache License, Version 2.0

import sys

from setuptools.command.develop import develop as _develop


class develop(_develop):  # noqa: N801
    """Like develop, but honor the build_scripts executable option."""

    def install_wrapper_scripts(self, dist):  # noqa: D102
        from setuptools.command.develop import VersionlessRequirement
        from setuptools.command.easy_install import ScriptWriter

        if self.exclude_scripts:
            return
        bs_cmd = self.get_finalized_command('build_scripts')  # fmt: skip
        executable = getattr(bs_cmd, 'executable', None)  # fmt: skip
        if executable == sys.executable:
            executable = [executable]
        writer = ScriptWriter.best()
        command = writer.command_spec_class.best().from_param(executable)
        dist = VersionlessRequirement(dist)
        for args in writer.get_args(dist, command.as_header()):
            self.write_script(*args)
