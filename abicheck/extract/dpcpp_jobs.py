# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Select the DPC++ frontend job that produces the requested SYCL AST.

Some drivers still schedule a device and a host job with offload selectors.
Others route both ASTs through a text bundler. Use the driver's ``-###``
plan to acquire the selected document and retain any integration-file
dependency from device to host.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from ..errors import AstContextAmbiguousError
from ..model.execution_cache import memoized

__all__ = [
    "executable_revision",
    "host_and_device_are_available",
    "host_only_request_usable",
    "sycl_device_replay_job",
    "sycl_host_replay_jobs",
    "sycl_host_selector",
]


def sycl_host_selector(tokens: list[str] | tuple[str, ...]) -> str:
    """Use the host selector supported by the configured offload driver."""
    for token in reversed(tokens):
        if token in ("--offload-host-only", "-fsycl-host-only"):
            return token
    for token in reversed(tokens):
        if token == "--offload-new-driver":
            return "--offload-host-only"
        if token == "--no-offload-new-driver":
            break
    return "-fsycl-host-only"


def executable_revision(clang_bin: str) -> str:
    """A memo key that changes when the executable *clang_bin* resolves to
    is replaced: its resolved path, size, inode and modification time."""
    import os
    import shutil

    path = os.path.realpath(shutil.which(clang_bin) or clang_bin)
    try:
        st = os.stat(path)
    except OSError:
        return f"{path}:unavailable"
    return f"{path}:{st.st_size}:{st.st_ino}:{st.st_mtime_ns}"


@memoized(maxsize=64)
def host_and_device_are_available(clang_bin: str, identity: str) -> bool:
    """Probe whether this executable schedules separate SYCL frontends."""
    del identity  # used in the memo key
    jobs = _driver_jobs([clang_bin, "-fsycl", "-fsyntax-only", "-x", "c++", "-"])
    return bool(jobs and _driver_sycl_pair(_frontend_jobs(jobs)))


def host_only_request_usable(
    clang_bin: str, identity: str, tokens: tuple[str, ...]
) -> bool:
    """Whether a ``-fsycl -fsycl-host-only`` request yields one host AST
    document -- natively, or through :func:`sycl_host_replay_jobs`. Anything
    else the driver plans is left to the multi-document selector. Memoized
    per executable revision (*identity*, the caller's content identity of
    *clang_bin*)."""
    return _host_only_single_pass(clang_bin, identity, tokens)


@memoized(maxsize=64)
def _host_only_single_pass(
    clang_bin: str, identity: str, tokens: tuple[str, ...]
) -> bool:
    del identity  # keys the memo on the executable's content

    cmd = [clang_bin, *tokens, "-fsycl", sycl_host_selector(tokens)]
    cmd += ["-fsyntax-only", "-x", "c++", "-"]
    jobs = _driver_jobs(cmd)
    if jobs is None:
        return True  # cannot ask: keep the documented host-only behaviour
    return bool(jobs) and (
        _driver_sycl_pair(_frontend_jobs(jobs)) is not None
        or not any("-fsycl-is-device" in job for job in jobs)
    )


def _driver_jobs(cmd: list[str], *, cwd: str | None = None) -> list[list[str]] | None:
    """The jobs *cmd* would run (``-###``), each as an argv; ``None`` when
    the driver cannot be asked."""
    from .._compiler_options import split_command_line
    from ..deadline import PROBE_HANG_TIMEOUT_S, run_bounded

    try:
        proc = run_bounded(
            [*cmd, "-###"],
            timeout=PROBE_HANG_TIMEOUT_S,
            capture_output=True,
            text=True,
            input="",
            cwd=cwd,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode:
        # Intel 2025.0 rejects the newer spelling. Its ordinary SYCL plan
        # still has the same two jobs. Only use that plan when we can replay
        # it explicitly: the caller cannot run the rejected driver command.
        if (
            "-fsycl-host-only" in cmd
            and "unknown argument: '-fsycl-host-only'" in proc.stderr
        ):
            plain = [arg for arg in cmd if arg != "-fsycl-host-only"]
            ordinary = (
                _driver_jobs(plain) if cwd is None else _driver_jobs(plain, cwd=cwd)
            )
            if ordinary:
                frontends = _frontend_jobs(ordinary)
                if "-E" in cmd:
                    frontends = _drop_device_preprocessor(frontends)
                if _driver_sycl_pair(frontends):
                    return ordinary
        return []
    # Clang's printArg escapes quotes, backslashes and dollars on every OS.
    # POSIX tokenization decodes the first two inside the printed quotes.
    return [
        [
            argument.replace(r"\$", "$")
            for argument in split_command_line(line, cl_style=False)
        ]
        for line in proc.stderr.splitlines()
        if line.startswith(' "')
    ]


def _split_device_host(
    jobs: list[list[str]],
) -> tuple[list[str], list[str]] | None:
    """``(device, host)`` when *jobs* are exactly one SYCL device and one
    host ``-cc1``, else ``None``."""
    device = [j for j in jobs if "-cc1" in j and "-fsycl-is-device" in j]
    host = [j for j in jobs if "-cc1" in j and "-fsycl-is-host" in j]
    if len(jobs) != 2 or len(device) != 1 or len(host) != 1 or device[0] is host[0]:
        return None
    return device[0], host[0]


def _driver_sycl_pair(jobs: list[list[str]]) -> tuple[list[str], list[str]] | None:
    prerequisites = _legacy_integration_jobs(jobs)
    return _split_device_host([job for job in jobs if job not in prerequisites])


def _legacy_integration_jobs(jobs: list[list[str]]) -> tuple[list[str], ...]:
    """Identify legacy footer assembly and the optional host dependency scan."""
    if len(jobs) not in (3, 4):
        return ()
    scans = [job for job in jobs if "-cc1" in job and "-Eonly" in job]
    frontends = [job for job in jobs if "-cc1" in job and "-Eonly" not in job]
    external = [job for job in jobs if "-cc1" not in job]
    if (
        len(external) != 1
        or len(scans) > 1
        or not (pair := _split_device_host(frontends))
    ):
        return ()
    device, host = pair
    (append,) = external
    if (
        len(append) != 6
        or Path(append[0]).stem != "append-file"
        or Path(append[0]).parent != Path(device[0]).parent
        or not append[2].startswith("--append=")
        or not append[3].startswith("--orig-filename=")
        or Path(append[3].removeprefix("--orig-filename=")) != Path(append[1])
        or not append[4].startswith("--output=")
        or append[5] != "--use-include"
        or device[-1] != append[1]
        or f"-fsycl-int-footer={append[2].removeprefix('--append=')}" not in device
        or host[-1] != append[4].removeprefix("--output=")
    ):
        return ()
    if scans:
        (scan,) = scans
        header = next(
            (
                token.removeprefix("-fsycl-int-header=")
                for token in device
                if token.startswith("-fsycl-int-header=")
            ),
            "",
        )
        if (
            "-fsycl-is-host" not in scan
            or "-fsycl-is-device" in scan
            or "-dependency-file" not in scan[:-1]
            or not header
            or header not in scan
            or scan[-1] != append[1]
        ):
            return ()
    return (*scans, append)


def _frontend_jobs(jobs: list[list[str]]) -> list[list[str]]:
    """Drop a final text bundler only if it merely packages the frontend output."""
    if not jobs or not jobs[-1] or Path(jobs[-1][0]).stem != "clang-offload-bundler":
        return jobs
    *frontends, bundler = jobs
    outputs = {
        job[job.index("-o") + 1]
        for job in frontends
        if "-cc1" in job and "-o" in job[:-1]
    }
    inputs = {
        arg.removeprefix("-input=") for arg in bundler if arg.startswith("-input=")
    }
    if (
        "-type=ii" in bundler
        and "-output=-" in bundler
        and "-unbundle" not in bundler
        and len(outputs) == len(frontends)
        and outputs == inputs
    ):
        return frontends
    return jobs


def _drop_device_preprocessor(jobs: list[list[str]]) -> list[list[str]]:
    for index, job in enumerate(jobs):
        if "-fsycl-is-host" in job:
            # The legacy driver also preprocesses the device sources after the
            # host job. Only the preceding jobs supply its integration files.
            return jobs[: index + 1] + [
                tail
                for tail in jobs[index + 1 :]
                if not ("-fsycl-is-device" in tail and "-E" in tail)
            ]
    return jobs


def spelled_parent(path: str) -> str:
    """The directory part of *path*, spelled exactly as the driver spelled it.

    The relocation uses the driver's spelling to split into directory and
    filename, which may use either slash convention on any host.
    """
    cut = max(path.rfind("/"), path.rfind("\\"))
    return path[:cut] if cut > 0 else ""


def sycl_host_replay_jobs(
    cmd: list[str], scratch: Path, *, cwd: str | None = None
) -> tuple[list[str], ...] | None:
    """Select the host job and any preceding device integration-file producers."""
    if not {"-fsycl-host-only", "--offload-host-only"}.intersection(cmd):
        return None
    jobs = _driver_jobs(cmd) if cwd is None else _driver_jobs(cmd, cwd=cwd)
    if not jobs and "-fsycl-host-only" in cmd:
        from ..errors import AstContextMissingError

        raise AstContextMissingError(
            "cannot establish a host compilation job for -fsycl-host-only"
        )
    preprocess = "-E" in cmd
    replay = (
        _select_replay(jobs, scratch, "host", "-dD" if preprocess else "-ast-dump=json")
        if jobs is not None
        else None
    )
    return replay if replay and len(replay) > 1 else None


def sycl_device_replay_job(
    cmd: list[str], scratch: Path, target: str, *, cwd: str | None
) -> list[str]:
    """Select one device frontend from the recorded target list."""
    from ..errors import AstContextMissingError

    jobs = _driver_jobs(cmd, cwd=cwd)
    flag = "-dD" if "-E" in cmd else "-ast-dump=json"
    replay = (
        _select_replay(jobs, scratch, "device", flag, target=target) if jobs else None
    )
    if not replay:
        raise AstContextMissingError(
            f"cannot establish a DPC++ device job for {target}"
        )
    return replay[0]


def sycl_context_replay_jobs(
    cmd: list[str],
    scratch: Path,
    context: str,
    *,
    frontend_flag: str = "-ast-dump=json",
) -> tuple[list[str], ...] | None:
    """Plan a single-context frontend dump, or leave other plans to the caller."""
    jobs = _driver_jobs(cmd)
    return _select_replay(jobs, scratch, context, frontend_flag) if jobs else None


def run_sycl_prerequisites(
    replay: tuple[list[str], ...], *, timeout: float
) -> subprocess.CompletedProcess[str] | None:
    """Run the integration-file producers and return the first failure, if any."""
    from ..deadline import run_bounded

    for job in replay[:-1]:
        result = run_bounded(
            job,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
        )
        if result.returncode != 0:
            return result
    return None


def _select_replay(
    jobs: list[list[str]],
    scratch: Path,
    context: str,
    frontend_flag: str = "-ast-dump=json",
    *,
    target: str | None = None,
) -> tuple[list[str], ...] | None:
    frontends = _frontend_jobs(jobs)
    bundled = frontends is not jobs
    preprocess = frontend_flag == "-dD"
    if preprocess and context == "host":
        frontends = _drop_device_preprocessor(frontends)
    integration_jobs = _legacy_integration_jobs(frontends)
    frontends = [job for job in frontends if job not in integration_jobs]
    devices = [job for job in frontends if "-cc1" in job and "-fsycl-is-device" in job]
    hosts = [job for job in frontends if "-cc1" in job and "-fsycl-is-host" in job]
    if len(devices) + len(hosts) != len(frontends) or any(
        "-fsycl-is-host" in job for job in devices
    ):
        return None
    matches = devices if context == "device" else hosts
    if target is not None:
        matches = [job for job in matches if _device_job_target(job) == target]
    if len(matches) > 1:
        raise AstContextAmbiguousError(
            f"DPC++ planned {len(matches)} {target or context} frontend jobs. "
            "Select one device with the compiler's -fsycl-targets option."
        )
    if not matches:
        return None
    selected = matches[0]
    prerequisites = devices if context == "host" else []
    # The legacy host-only helper also handles plans without an AST flag.
    if frontend_flag not in selected and (
        bundled or context == "device" or not prerequisites
    ):
        return None
    integration_paths = {
        tok.split("=", 1)[1]
        for job in (*prerequisites, selected)
        for tok in job
        if tok.startswith(("-fsycl-int-header=", "-fsycl-int-footer="))
    }
    if integration_jobs and context == "host":
        integration_paths.add(integration_jobs[-1][4].removeprefix("--output="))
    relocated_paths = {
        path: str(scratch) + path[len(parent) :]
        for path in integration_paths
        if (parent := spelled_parent(path))
    }

    def relocate_token(token: str) -> str:
        if token in relocated_paths:
            return relocated_paths[token]
        option, eq, value = token.partition("=")
        if value in relocated_paths:
            return option + eq + relocated_paths[value]
        return token

    def relocate(job: list[str]) -> list[str]:
        return [
            relocate_token(tok)
            for tok in (_bundled_frontend(job, preprocess) if bundled else job)
        ]

    producers = tuple(
        [token for token in relocate(job) if token != frontend_flag]
        for job in prerequisites
    )
    if context == "host":
        producers += tuple(
            [relocate_token(token) for token in job if token != frontend_flag]
            for job in integration_jobs
        )
    return (*producers, relocate(selected))


def _device_job_target(job: list[str]) -> str:
    if "-triple" not in job[:-1]:
        return ""
    target = job[job.index("-triple") + 1].partition("-")[0]
    if target == "nvptx64" and "-target-cpu" in job[:-1]:
        return f"nvptx64@{job[job.index('-target-cpu') + 1]}"
    if target != "spir64_gen":
        return target
    # Intel GPU variants share the cc1 triple. The driver adds its target
    # predefine as one token, while user -D flags reach cc1 as pairs.
    variants = {
        flag.removeprefix("-D__SYCL_TARGET_").removesuffix("__").lower()
        for flag in job
        if flag.startswith("-D__SYCL_TARGET_INTEL_GPU_") and flag.endswith("__")
    }
    if len(variants) > 1:
        return ""
    return next(iter(variants), target)


def _bundled_frontend(job: list[str], preprocess: bool) -> list[str]:
    # The driver schedules a preprocessor action for the text bundler.
    # Parsing is needed for layouts and to generate host integration files.
    redirected = list(job)
    redirected[redirected.index("-o") + 1] = "-"
    if not preprocess and "-E" in redirected:
        redirected[redirected.index("-E")] = "-fsyntax-only"
    return redirected
