# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Bounded PyFluent exit for explicitly disposable local headless sessions.

Never applies to attached, GUI, remote, or cleanup-disabled sessions. The
caller must use this only inside the upstream disconnect lock, after in-flight
operations finish. Uncertain Runner executions do not request disconnect.
"""


def owned_exit_options(connect_kwargs):
    if (connect_kwargs.get('ui_mode') != 'no_gui'
            or connect_kwargs.get('cleanup_on_exit') is not True
            or any(connect_kwargs.get(key) for key in (
                'ip', 'port', 'server_info_file', 'scheduler_options',
                'start_container', 'container_dict'))):
        return {}
    return {'timeout': 30, 'timeout_force': True, 'wait': 30}


def bounded_exit(original_exit, options):
    def exit_session(**kwargs):
        return original_exit(**{**options, **kwargs})
    return exit_session
