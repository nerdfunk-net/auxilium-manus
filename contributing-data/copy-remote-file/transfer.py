"""Copies one file over SFTP into the target folder, without following links."""

import errno
import os
import secrets
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

import paramiko

from errors import FetchError
from jobs import DEFAULT_MAX_DOWNLOAD_BYTES, remote_name

# Read requests that may be open at once, so that a large file is not queued as a whole
PREFETCH_REQUESTS = 64
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY


@contextmanager
def open_parent(root: Path, target: Path) -> Iterator[int]:
    """Creates the folders of target and yields a descriptor of the last one.

    A pull or somebody on the host can put a symbolic link into the clone at any time, so
    every folder is opened relative to the one before and links are refused. What is then
    done relative to the descriptor stays in that folder, even if it is renamed.
    """
    path = root
    folder = None
    try:
        root.mkdir(parents=True, exist_ok=True)
        folder = os.open(root, DIRECTORY)
        for part in target.parent.relative_to(root).parts:
            path /= part
            try:
                os.mkdir(part, dir_fd=folder)
            except FileExistsError:
                pass
            child = os.open(part, DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
            os.close(folder)
            folder = child
    except OSError as exc:
        if folder is not None:
            os.close(folder)
        if exc.errno in (errno.ELOOP, errno.ENOTDIR) and path.is_symlink():
            raise FetchError(f"The destination contains a symbolic link: {path}") from exc
        raise FetchError(f"Cannot create the folder {path}: {exc}") from exc
    try:
        yield folder
    finally:
        os.close(folder)


class LimitedWriter:
    """Passes data on to a file until the limit is reached."""

    def __init__(self, file: BinaryIO, limit: int, remote_file: str):
        self.file, self.left, self.limit = file, limit, limit
        self.remote_file = remote_file

    def write(self, data: bytes) -> int:
        self.left -= len(data)
        if self.left < 0:
            raise too_large(self.remote_file, self.limit)
        return self.file.write(data)


def too_large(remote_file: str, limit: int) -> FetchError:
    return FetchError(f"{remote_file} has more than {limit} bytes (max_download_bytes).")


def download(
    client: paramiko.SSHClient,
    remote_file: str,
    target: Path,
    timeout: float,
    *,
    root: Path | None = None,
    max_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES,
) -> None:
    """Copies remote_file to target; no folder below root may be a link."""
    remote_name(remote_file)
    # SFTP has no shell: "~/" is resolved relative to the home directory
    remote_file = remote_file.removeprefix("~/")

    with client.open_sftp() as sftp, open_parent(root or target.parent, target) as folder:
        if channel := sftp.get_channel():
            channel.settimeout(timeout)
        # A new file with a random name: nothing that exists, e.g. a link, is written through
        partial = f".{target.name}.{secrets.token_hex(8)}.part"
        try:
            # The announced size; the writer covers files that are longer than that
            if (sftp.stat(remote_file).st_size or 0) > max_bytes:
                raise too_large(remote_file, max_bytes)
            handle = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=folder)
            with os.fdopen(handle, "wb") as fh:
                os.fchmod(fh.fileno(), stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)
                sftp.getfo(
                    remote_file,
                    LimitedWriter(fh, max_bytes, remote_file),
                    max_concurrent_prefetch_requests=PREFETCH_REQUESTS,
                )
            # Replaces only after a complete download
            os.replace(partial, target.name, src_dir_fd=folder, dst_dir_fd=folder)
        except OSError as exc:
            raise FetchError(f"Copying {remote_file} failed: {exc}") from exc
        finally:
            try:
                os.unlink(partial, dir_fd=folder)
            except FileNotFoundError:
                pass
