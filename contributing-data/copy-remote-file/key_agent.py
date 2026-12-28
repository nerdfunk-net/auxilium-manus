"""A private ssh-agent that holds the unlocked keys for as long as the daemon runs."""

import getpass
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import paramiko

from errors import FetchError

ASKPASS = Path(__file__).with_name("askpass.sh")
PASSPHRASE_ATTEMPTS = 3
TOOL_TIMEOUT = 30
AGENT_START_TIMEOUT = 5
AGENT_STOP_TIMEOUT = 5

log = logging.getLogger("ssh_fetch.agent")


class KeyAgent:
    def __init__(self, directory: Path):
        self.directory = directory
        self.socket = directory / "agent.sock"
        # Passphrases that worked, so that keys sharing one are asked for only once
        self._passphrases: list[str] = []

    def unlock(self, key: Path, name: str) -> Path:
        """Adds the key to the agent and returns a file holding its public key."""
        _check_readable(key)
        # The empty passphrase covers keys without one
        for passphrase in ["", *self._passphrases]:
            if self._add(key, passphrase).returncode == 0:
                return self._write_public_key(key, name, passphrase)
        passphrase = self._ask(key)
        self._passphrases.append(passphrase)
        return self._write_public_key(key, name, passphrase)

    def agent_key(self, public_key: Path) -> paramiko.PKey:
        """The key in the agent that belongs to the public key, for use with paramiko."""
        blob = public_key.read_text().split()[1]
        for key in paramiko.Agent().get_keys():
            if key.get_base64() == blob:
                return key
        raise FetchError(f"The ssh-agent does not hold the key of {public_key.name}.")

    def _ask(self, key: Path) -> str:
        if not sys.stdin.isatty():
            raise FetchError(f"The key needs a passphrase, but there is no terminal: {key}")

        # A full line, so that "docker logs" shows it (the prompt itself has no line ending)
        print("Waiting for the passphrase of the SSH key.", flush=True)

        failed = 0
        error = ""
        while failed < PASSPHRASE_ATTEMPTS:
            passphrase = getpass.getpass(f"Passphrase for {key}: ")
            # Pressing Enter only shows the prompt again, e.g. after "docker attach"
            if not passphrase:
                continue
            result = self._add(key, passphrase)
            if result.returncode == 0:
                return passphrase
            failed += 1
            error = result.stderr.strip()
            print(f"Wrong passphrase ({failed}/{PASSPHRASE_ATTEMPTS}).", file=sys.stderr)
        raise FetchError(f"Could not unlock the key {key}. {error}".strip())

    def _add(self, key: Path, passphrase: str) -> subprocess.CompletedProcess[str]:
        return self._run(["ssh-add", str(key)], passphrase)

    def _write_public_key(self, key: Path, name: str, passphrase: str) -> Path:
        result = self._run(["ssh-keygen", "-y", "-f", str(key)], passphrase)
        if result.returncode != 0:
            raise FetchError(f"Cannot read the public key of {key}: {result.stderr.strip()}")
        target = self.directory / f"{name}.pub"
        target.write_text(result.stdout)
        target.chmod(0o600)
        return target

    def _run(self, command: list[str], passphrase: str) -> subprocess.CompletedProcess[str]:
        env = os.environ | {
            "SSH_AUTH_SOCK": str(self.socket),
            "SSH_ASKPASS": str(ASKPASS),
            "SSH_ASKPASS_REQUIRE": "force",
            "SSH_FETCH_PASSPHRASE": passphrase,
        }
        try:
            return subprocess.run(
                command,
                check=False,
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=TOOL_TIMEOUT,
            )
        except subprocess.TimeoutExpired as exc:
            raise FetchError(f"{command[0]} did not answer.") from exc


def _check_readable(key: Path) -> None:
    if not key.is_file():
        raise FetchError(f"Private key not found: {key}")
    if not os.access(key, os.R_OK):
        raise FetchError(f"Private key is not readable by user ID {os.getuid()}: {key}")


def _wait_for_socket(socket: Path, process: subprocess.Popen) -> None:
    deadline = time.monotonic() + AGENT_START_TIMEOUT
    while not socket.exists():
        if process.poll() is not None or time.monotonic() > deadline:
            raise FetchError("Could not start ssh-agent.")
        time.sleep(0.05)


def _stop(process: subprocess.Popen) -> bool:
    """Stops the agent; False if it had to be killed."""
    process.terminate()
    try:
        process.wait(timeout=AGENT_STOP_TIMEOUT)
        return True
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=AGENT_STOP_TIMEOUT)
        return False


@contextmanager
def running_agent() -> Iterator[KeyAgent]:
    """Starts ssh-agent and points SSH_AUTH_SOCK to it; stops it on exit."""
    directory = Path(tempfile.mkdtemp(prefix="ssh-fetch-"))
    agent = KeyAgent(directory)
    previous = os.environ.get("SSH_AUTH_SOCK")
    process = None
    try:
        # Own session: Ctrl-C on the terminal must not reach the agent directly
        process = subprocess.Popen(
            ["ssh-agent", "-D", "-a", str(agent.socket)],
            stdout=subprocess.DEVNULL,
            start_new_session=True,
        )
        _wait_for_socket(agent.socket, process)
        os.environ["SSH_AUTH_SOCK"] = str(agent.socket)
        yield agent
    finally:
        if previous is None:
            os.environ.pop("SSH_AUTH_SOCK", None)
        else:
            os.environ["SSH_AUTH_SOCK"] = previous
        try:
            if process and not _stop(process):
                log.error("ssh-agent did not stop and was killed.")
                raise FetchError("ssh-agent did not stop and was killed.")
        finally:
            shutil.rmtree(directory, ignore_errors=True)
