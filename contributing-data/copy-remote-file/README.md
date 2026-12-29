# ssh-fetch

A container that runs commands on one or more remote servers over SSH and copies a file from
them, on a cron schedule. It can commit those files to a git repository and push them. You type the SSH key
passphrases once after each start; they are never stored on disk.

Each run with a `[git]` section: `git pull`; then for every server and task, one after the
other, run the command, copy the file into the clone and commit it if the content changed;
finally one `git push`.

## Prepare the server

You need Docker with the Compose plugin.

1. Copy this folder to the server.
2. Create the settings file and clone the repository that receives the file:

   ```bash
   cp .env.example .env
   git clone git@git.example.com:team/backups.git ~/backup-repo       # auth = "ssh"
   git clone https://git.example.com/team/backups.git ~/backup-repo   # auth = "token"
   ```

   The clone must be on the configured branch, and the branch must have at least one commit.
   Choose the URL that fits your [Git authentication](#git-authentication). Use the full host
   name: host aliases from your `~/.ssh/config` do not exist in the container.

3. Edit `.env`: set `APP_UID` and `APP_GID` to the output of `id -u` and `id -g`, and set the
   absolute paths of the key folder (`SSH_KEY_DIR`, see [Servers and tasks](#servers-and-tasks)),
   the clone and the `known_hosts` file, plus `GIT_KEY_FILE`
   for `auth = "ssh"` or, if you use a token file, `GIT_TOKEN_FILE`. That user must be able to
   read these files and write to the clone. Give the git key or token write access to this one
   repository only. `APP_UID` and `APP_GID` are applied when the container starts, so changing
   them needs no rebuild.
4. Make sure every remote server is in `known_hosts`, and with `auth = "ssh"` the git server too;
   unknown servers are rejected:

   ```bash
   ssh-keyscan -p 22 server.example.com git.example.com >> ~/.ssh/known_hosts
   ```

   Compare the fingerprint (`ssh-keygen -lf ~/.ssh/known_hosts`) with the one of the server's
   administrator before you trust it.
5. Edit `config.toml`: servers, tasks, `[git]` and schedule.

## Servers and tasks

`[[server]]` and `[[task]]` use double brackets: each block adds one entry to a list.

```toml
[ssh]
private_key = "/keys/servers/default"   # for servers without their own key
known_hosts = "/keys/known_hosts"

[[server]]
name = "web01"
host = "192.168.1.10"
user = "deploy"

[[server]]
name = "db01"
host = "192.168.1.20"
port = 2222
user = "backup"
private_key = "/keys/servers/db01"

[[task]]
command = "crontab -l > /tmp/crontab.txt"
remote_file = "/tmp/crontab.txt"
local_file = "crontabs/{server}.txt"
```

| Server setting | Meaning |
| --- | --- |
| `name` | unique; letters, digits, `.`, `_`, `-` |
| `host`, `user` | address and login name |
| `port` | default 22 |
| `private_key` | default: `[ssh] private_key` |

| Task setting | Meaning |
| --- | --- |
| `command`, `remote_file` | run this command, then copy this file |
| `local_file` | destination path, default `{server}/<name of remote_file>` |
| `command_timeout` | seconds without output, default unlimited |
| `log_output` | `true` logs the command and its output |
| `max_output_bytes` | output of the command, default 10 MiB |
| `max_download_bytes` | size of the copied file, default 10 MiB |

Do not put secrets into `command`: the remote server shows it in its process list.

**Keys.** `SSH_KEY_DIR` is mounted at `/keys/servers`. Use a dedicated folder that holds copies
of the needed keys only (links that point outside of it do not work in the container). With one
key for all servers, copy it there as `default`:

```bash
mkdir -m 700 ~/ssh-fetch-keys
cp ~/.ssh/id_ed25519 ~/ssh-fetch-keys/default
```

**Destination.** `local_file` is a path below `[git] target_dir` (without git: below
`[output] local_dir`). No server folder is added. `{server}` is replaced by the server name,
so `crontabs/{server}.txt` puts all servers into one folder. Two tasks or servers must not write
the same file, also not names that differ only in case (`A.txt` and `a.txt`, or the servers
`Web01` and `web01`). This, absolute paths, `..`, `.git`, control characters and symbolic links
are rejected.

**Own tasks.** A server with `[[server.task]]` blocks below it runs those *instead of* the
shared `[[task]]` blocks:

```toml
[[server]]
name = "db01"
host = "192.168.1.20"
user = "backup"

[[server.task]]
command = "pg_dumpall --schema-only > /tmp/schema.sql"
remote_file = "/tmp/schema.sql"
local_file = "databases/{server}.sql"
```

**Coming from a single `[server]`:** write `[[server]]` with a `name`, `[[task]]` instead of
`[task]`, move `local_dir` to `[output]`, and replace `SSH_KEY_FILE` in `.env` by
`SSH_KEY_DIR`. Files now land in a new path (by default below a folder per server); move the old
file with `git mv` if you want to keep its history.

## Git authentication

Set `[git] auth` in `config.toml`. It must fit the remote URL of the clone.

| `auth` | Remote URL | Credential |
| --- | --- | --- |
| `ssh` (default) | `git@git.example.com:team/backups.git` | `ssh_key`, unlocked at startup |
| `token` | `https://git.example.com/team/backups.git` | access token |

For `token`, give the token write access to this one repository only. There are two ways to
provide it:

- **Typed at startup** (nothing on disk): leave `token_file` unset. Attach as described below.
  A wrong token is only noticed by the first run, so check its log before you detach.
- **From a file** (no typing for git): put the token into a file, `chmod 600` it, set
  `GIT_TOKEN_FILE` in `.env` and `token_file = "/keys/git_token"`. The token is then stored
  unencrypted on the server.

Do not put the token into the remote URL; the script refuses that. `username` defaults to
`oauth2`; change it if your git server expects another one.

With `token` you need no git key, and the git server does not have to be in `known_hosts`.

## Private certificates

Needed only if the remote URL is `https://` and the git server's certificate is self-signed or
issued by your own certificate authority. Without it, every run fails at `git pull` with a
certificate error.

1. **Get the certificate** from the administrator of the git server, as a PEM file (text that
   starts with `-----BEGIN CERTIFICATE-----`):
   - your own authority: its root certificate, followed in the same file by any intermediate
     certificates the server does not send itself;
   - self-signed server: the server certificate.

   Do not copy it from the server connection without comparing its fingerprint
   (`openssl x509 -in company-ca.pem -noout -fingerprint -sha256`) with the administrator's.
   A DER file (`.der`, or a binary `.cer`) must be converted first:

   ```bash
   openssl x509 -inform der -in company-ca.cer -out company-ca.pem
   ```

2. **Set the path on the host** in `.env`. The user `APP_UID` must be able to read the file. A
   CA certificate is not a secret; never put a private key here.

   ```bash
   GIT_CA_FILE=/home/youruser/certs/company-ca.pem
   ```

3. **Tell the script to use it** in `config.toml`. This is the path inside the container, so
   keep it exactly like this:

   ```toml
   [git]
   ca_file = "/keys/git_ca.pem"
   ```

4. **Clone with the same certificate**, unless your host already trusts it:

   ```bash
   GIT_SSL_CAINFO=/home/youruser/certs/company-ca.pem \
       git clone https://git.example.com/team/backups.git ~/backup-repo
   ```

5. Run `docker compose up -d`, then `docker attach ssh-fetch`.

You need both `GIT_CA_FILE` and `ca_file`. The name in the remote URL must be one the server
certificate was issued for; a CA file does not fix a wrong hostname or an expired certificate.
After replacing the file, run `docker compose up -d --force-recreate` and attach again.

There is deliberately no option to switch certificate verification off: anyone intercepting the
connection could then capture your token.

## Build behind a proxy

Set the proxy in `.env` or export it in your shell (the shell wins), then build as usual:

```bash
export HTTP_PROXY=192.168.178.1:8080
export HTTPS_PROXY=192.168.178.1:8080
export NO_PROXY=localhost,127.0.0.1    # optional
docker compose up -d --build
```

The proxy is used by `apt` and `pip` while the image is built; it is not stored in the image and
the compose file does not give it to the running container. The download of the base image
`python:3.14-slim` is done by the Docker daemon, which has its own proxy setting. A proxy that
inspects TLS with a company certificate is not supported by this build.

## Start the container

```bash
docker compose up -d --build
docker attach ssh-fetch
```

The terminal looks empty after `docker attach`, because the prompt was printed before you
attached. **Press Enter** to see it again, type the passphrase and press Enter. Nothing is shown
while you type. You are asked once per key, or only once if both keys have the same passphrase.
With `auth = "token"` and no `token_file`, the next prompt is `Git token:`.

When you see `Keys unlocked` and the first run, **detach with `Ctrl-P` then `Ctrl-Q`**.

Do not leave with `Ctrl-C`: it stops the script, Docker restarts the container, and you have to
enter the passphrases again.

The job runs once right after unlocking, then on the schedule.

## Daily use

| Task | Command |
| --- | --- |
| Follow the log | `docker compose logs -f` |
| Is it waiting for the passphrase? | `docker compose logs --tail 5` shows `Waiting for the passphrase` |
| Stop | `docker compose down` |
| Restart (asks for passphrases and a typed token again) | `docker compose restart`, then `docker attach ssh-fetch` |
| Apply a changed `config.toml` | same as restart |
| Apply a changed `.env` | `docker compose up -d`, then `docker attach ssh-fetch` |
| Apply a changed script | `docker compose up -d --build`, then `docker attach ssh-fetch` |

**After a server reboot** the container starts again but does nothing until you attach and
enter the passphrase. Nobody is notified, so check after a reboot.

## Behaviour

- A file is overwritten by every successful task. A failed download leaves the previous file
  in place.
- A server that cannot be reached or a failed task is logged, and the others still run. The run
  ends with the number of failed tasks.
- A commit is only made when the content changed. Use this for small text files; git keeps
  every version.
- A failed push is retried by the next run.
- If someone else changed the same lines while a commit was waiting to be pushed, the fetched
  file wins.
- Without a `[git]` section the files are only copied into `[output] local_dir` (`/data` in the
  container, which is the folder set as `REPO_DIR`); no git key or token is needed.
- The command and its output are not written to the log, because they may contain secrets. To
  debug a failing command set `log_output = true` in its task. A command that prints more than
  `max_output_bytes` (10 MiB) fails the task.
- The fetched file is committed even if a `.gitignore` of the repository matches it.
- A failed run is written to the log; the next run happens as scheduled. There are no other
  notifications.
- Runs never overlap. Times missed during a long run are skipped.
- Stopping the container during a run aborts the download. The command on the remote server
  may keep running.
- With three wrong passphrases, a missing file or an invalid `config.toml` the script exits and
  Docker restarts it. The log shows why.

## Rules for the clone

The clone can be changed from the host and by pushes to the repository, while the script holds
your keys or token. It therefore checks the following before every run:

- **Remote URL:** `auth = "ssh"` accepts `user@host:path` and `ssh://` only, `auth = "token"`
  accepts `https://` only. This applies to every fetch and push URL.
- **Clone config:** `.git/config` may only contain ordinary settings (core file settings,
  `remote.*.url`/`pushurl`/`fetch`, `branch.*`, `user.name`/`email`). Anything else stops the
  run and is named in the log; remove it with `git -C ~/backup-repo config --unset <name>`.
  This rejects for example `http.*`, `url.*.insteadOf`, `include.path`, filters and LFS.
- **Hooks** of the clone are never run.
- **Symbolic links:** `target_dir` must not contain one.

## Schedule

`[schedule] cron` in `config.toml` has five fields: minute, hour, day of month, month, day of
week. `timezone` is a name such as `Europe/Berlin` (default `UTC`).

| `cron` | Meaning |
| --- | --- |
| `*/15 * * * *` | every 15 minutes |
| `0 2 * * *` | every day at 02:00 |
| `30 6 * * 1-5` | Monday to Friday at 06:30 |

## Security

The unlocked keys are held by an `ssh-agent` inside the container. Anyone with root or Docker
access on the server can use them, so limit who has that access.

## Tests

```bash
# also needs git and the OpenSSH client tools
pip install -r requirements.txt pytest
python -m pytest
```
