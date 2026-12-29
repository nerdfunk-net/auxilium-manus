"""The existing git clone that the fetched file is committed and pushed to."""

import getpass
import logging
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from errors import FetchError
from jobs import check_positive

DEFAULT_GIT_TIMEOUT = 120
DEFAULT_MESSAGE = "Update {file} ({timestamp})"
DEFAULT_USERNAME = "oauth2"
AUTH_METHODS = ("ssh", "token")
ASKPASS = Path(__file__).with_name("git_askpass.sh")

# The only settings the config of the clone may have. Many others run programs or change where
# and how git connects, for example http.*, url.*, core.hooksPath, core.fsmonitor or filter.*
ALLOWED_CLONE_CONFIG = re.compile(
    r"core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode"
    r"|symlinks|autocrlf|eol|safecrlf|quotepath|compression|untrackedcache)"
    r"|remote\..+\.(url|pushurl|fetch|tagopt|prune|followremotehead)"
    r"|branch\..+\.(remote|merge|rebase)"
    r"|user\.(name|email)"
    r"|extensions\.objectformat"
    r"|init\.defaultbranch|pull\.(rebase|ff)|push\.default|fetch\.prune",
    re.IGNORECASE,
)
# "ssh://..." or "[user@]host:path"; anything else with "://" or "::" is another transport
SSH_URL = re.compile(r"ssh://[^/]+/.+|(?![^/]*::)(?!-)[^/:]+:(?!//).+")

log = logging.getLogger("ssh_fetch.git")


@dataclass(frozen=True)
class GitRepo:
    repo_dir: Path
    target_dir: Path
    remote: str
    branch: str
    author_name: str
    author_email: str
    message: str
    timeout: float
    auth: str = "ssh"
    ssh_command: str | None = None
    username: str = DEFAULT_USERNAME
    token: str | None = field(default=None, repr=False)
    ca_file: Path | None = None

    def check(self) -> None:
        """Fails at startup if the folder is not a usable clone."""
        if not (self.repo_dir / ".git").exists():
            raise FetchError(f"[git] repo_dir is not a git clone: {self.repo_dir}")
        self._check_clone()
        current = self._git("symbolic-ref", "--short", "HEAD").stdout.strip()
        if current != self.branch:
            raise FetchError(f"The clone is on branch {current!r}, expected {self.branch!r}.")

    def prepare_target_dir(self) -> None:
        """Creates target_dir. A pull can bring symbolic links that lead anywhere."""
        path = self.repo_dir
        for part in self.target_dir.relative_to(self.repo_dir).parts:
            path /= part
            if path.is_symlink():
                raise FetchError(f"[git] target_dir contains a symbolic link: {path}")
        self.target_dir.mkdir(parents=True, exist_ok=True)

    def _check_clone(self) -> None:
        # The clone is writable from outside, so this is repeated before every run
        listing = self._git("config", "--local", "--no-includes", "--name-only", "--list")
        unexpected = sorted(
            {key for key in listing.stdout.splitlines() if not ALLOWED_CLONE_CONFIG.fullmatch(key)}
        )
        if unexpected:
            raise FetchError(f"Remove these settings from the clone config: {', '.join(unexpected)}")
        self._check_remote_url()

    def _check_remote_url(self) -> None:
        # Fetch and push URLs can differ, and there can be several of them
        for option in ((), ("--push",)):
            result = self._git("remote", "get-url", "--all", *option, self.remote)
            for url in result.stdout.splitlines():
                self._check_url(url)

    def _check_url(self, url: str) -> None:
        # The URL is not printed, it may contain a secret
        if self.auth == "ssh":
            if not SSH_URL.fullmatch(url):
                raise FetchError('[git] auth = "ssh" needs an SSH remote URL.')
            return
        if not url.lower().startswith("https://"):
            raise FetchError('[git] auth = "token" needs an https:// remote URL.')
        if "@" in url.split("/")[2]:
            raise FetchError("Remove the user name and token from the remote URL of the clone.")

    def pull(self) -> None:
        # Commits that could not be pushed earlier are put on top of the remote ones.
        # "-X theirs" means: in a conflict the replayed commit, i.e. the fetched file, wins.
        self._check_clone()
        try:
            self._git("pull", "--rebase", "--autostash", "-X", "theirs", self.remote, self.branch)
        except FetchError:
            self._git("rebase", "--abort", check=False)
            raise

    def commit(self, file: Path, now: datetime, server: str = "") -> bool:
        """Commits the file if its content changed."""
        relative = str(file.relative_to(self.repo_dir))
        # "-f": the configured file is committed even if a .gitignore matches it
        self._git("add", "-f", "--", relative)
        # Git skips some names without an error, which would look like "No change"
        if self._git("ls-files", "--error-unmatch", "--", relative, check=False).returncode != 0:
            raise FetchError(f"git did not add the file: {relative}")
        if self._git("diff", "--cached", "--quiet", "--", relative, check=False).returncode == 0:
            log.info("No change: %s", relative)
            return False
        message = self.message.format(
            file=relative, server=server, timestamp=now.isoformat(timespec="seconds")
        )
        self._git("commit", "-m", message, "--", relative)
        log.info("Committed: %s", relative)
        return True

    def push(self) -> None:
        # Always run, so that commits left over from a failed push are sent too
        self._git("push", self.remote, f"HEAD:{self.branch}")

    def _git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        env = os.environ | {
            "GIT_AUTHOR_NAME": self.author_name,
            "GIT_AUTHOR_EMAIL": self.author_email,
            "GIT_COMMITTER_NAME": self.author_name,
            "GIT_COMMITTER_EMAIL": self.author_email,
            "GIT_TERMINAL_PROMPT": "0",
        }
        # Hooks and monitors would run with access to the unlocked keys or the token
        options = ["--literal-pathspecs", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false"]
        if self.ssh_command:
            env["GIT_SSH_COMMAND"] = self.ssh_command
        if self.ca_file:
            env["GIT_SSL_CAINFO"] = str(self.ca_file)
        if self.token:
            env |= {
                "GIT_ASKPASS": str(ASKPASS),
                "SSH_FETCH_GIT_USERNAME": self.username,
                "SSH_FETCH_GIT_TOKEN": self.token,
            }
            env.pop("GIT_SSL_NO_VERIFY", None)
            # No credential helper may store the token, and it is only sent with TLS checks
            options += ["-c", "credential.helper=", "-c", "http.sslVerify=true"]
        try:
            result = subprocess.run(
                ["git", "-C", str(self.repo_dir), *options, *args],
                check=False,
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise FetchError(f"git {args[0]} timed out after {self.timeout} seconds.") from exc
        if check and result.returncode != 0:
            error = result.stderr.strip()
            if self.token:
                error = error.replace(self.token, "***")
            raise FetchError(f"git {args[0]} failed: {error}")
        return result


def ssh_command(public_key: Path, known_hosts: Path) -> str:
    """The ssh call for git: only the given key of the agent, only known servers."""
    return shlex.join(
        [
            "ssh",
            "-i", str(public_key),
            "-o", "IdentitiesOnly=yes",
            "-o", f"UserKnownHostsFile={known_hosts}",
            "-o", "StrictHostKeyChecking=yes",
            "-o", "BatchMode=yes",
        ]
    )


def load_token(token_file: str | None) -> str:
    """Reads the token from the file or, without one, asks for it on the terminal."""
    if token_file:
        path = Path(token_file).expanduser()
        try:
            token = path.read_text().strip()
        except (OSError, UnicodeDecodeError) as exc:
            raise FetchError(f"Cannot read the token file {path}: {exc}") from exc
        if not token:
            raise FetchError(f"The token file is empty: {path}")
        return token

    if not sys.stdin.isatty():
        raise FetchError("No [git] token_file is set and there is no terminal to ask for it.")
    # A full line, so that "docker logs" shows it
    print("Waiting for the git token.", flush=True)
    # Pressing Enter only shows the prompt again, e.g. after "docker attach"
    while not (token := getpass.getpass("Git token: ").strip()):
        pass
    return token


def from_config(git: dict, config_dir: Path) -> GitRepo:
    """Builds the repository from the [git] section."""
    auth = git.get("auth", "ssh")
    if auth not in AUTH_METHODS:
        raise FetchError(f'[git] auth must be "ssh" or "token", not {auth!r}.')
    required = ["repo_dir", "author_name", "author_email"]
    if auth == "ssh":
        required.append("ssh_key")
    missing = [f"[git] {key}" for key in required if not git.get(key)]
    if missing:
        raise FetchError("Missing configuration entries: " + ", ".join(missing))

    repo_dir = Path(git["repo_dir"]).expanduser()
    if not repo_dir.is_absolute():
        repo_dir = config_dir / repo_dir
    repo_dir = repo_dir.resolve()

    # Not resolve(): symbolic links must stay visible for prepare_target_dir()
    target_dir = Path(os.path.normpath(repo_dir / git.get("target_dir", "")))
    if not target_dir.is_relative_to(repo_dir) or ".git" in target_dir.relative_to(repo_dir).parts:
        raise FetchError("[git] target_dir must be a folder inside the repository.")

    check_positive(git, "timeout", "[git]")
    message = git.get("commit_message", DEFAULT_MESSAGE)
    try:
        message.format(file="", server="", timestamp="")
    except (KeyError, IndexError, ValueError) as exc:
        raise FetchError("[git] commit_message may only use {file}, {server} and {timestamp}.") from exc

    return GitRepo(
        repo_dir=repo_dir,
        target_dir=target_dir,
        remote=git.get("remote", "origin"),
        branch=git.get("branch", "main"),
        author_name=git["author_name"],
        author_email=git["author_email"],
        message=message,
        timeout=git.get("timeout", DEFAULT_GIT_TIMEOUT),
        auth=auth,
        username=git.get("username", DEFAULT_USERNAME),
        ca_file=_ca_file(git.get("ca_file"), config_dir),
    )


def _ca_file(value: str | None, config_dir: Path) -> Path | None:
    """Certificate of a git server whose authority is not publicly known."""
    if not value:
        return None
    path = (config_dir / Path(value).expanduser()).resolve()
    if not path.is_file():
        raise FetchError(f"[git] ca_file is not a file: {path} (in Docker, set GIT_CA_FILE in .env)")
    return path
