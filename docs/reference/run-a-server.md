# Run a Recce server on its own machine

A Recce server takes full-pass jobs, hands their tasks to render nodes and keeps the results. It
renders nothing itself, so a small always-on Linux box or a Mac serves well. It installs from a
Studio, or from another server that has a server build (`make dist`), and downloads nothing else.

Platforms: Linux x86-64 and ARM64 (a systemd user service) and macOS on Apple silicon (launchd).
The download is about 65 MB on Linux x86-64, 59 MB on Linux ARM64 and 42 MB on a Mac; a render
node's is 219 to 365 MB. No root is needed. Linux needs glibc 2.34 or newer (Ubuntu 22.04, Debian 12),
`curl` and `tar`.

## Install

On the Studio's machine, `make dist` once. On the new machine:

```sh
curl -fsSL --insecure --pinnedpubkey 'sha256//<the Studio pin>' \
  'https://<studio>:8710/install/server.sh' | sh -s -- --host <address of the new machine>
```

The pin is the Studio's certificate key, the same one its node install lines carry. A source on
plain HTTP needs neither `--insecure` nor `--pinnedpubkey`, and the script says that the download
is not protected.

| Option | Meaning | Default |
|---|---|---|
| `--host` | The address the server listens on, beside 127.0.0.1 | 127.0.0.1: this machine only; the script lists the others |
| `--port` | The port | 8711 |
| `--dir` | The data folder: database, blobs, certificate, log | `~/.local/share/recce/server-data` |
| `--from`, `--pin` | Another source than the one that served the script | |
| `--no-start` | Write the service and start nothing | |

The script ends by printing the address, the certificate pin, one pairing code for the person's
Studio and the line that adds a render node. In the Studio: Settings → Recce servers → Link a
server → Pairing code. The code is valid for five minutes;
`~/.local/share/recce/server-app/recon-server pair-code --studio` makes another.

On Linux a user's services stop at logout unless lingering is on. The script says so and leaves it
to the person: `loginctl enable-linger <user>`. On macOS the server runs while the user is logged
in.

A machine that already has a server's data in `~/.cache/recce/server` (one run by hand) is not
given an empty second server: the script stops and asks for `--dir`. Another Recce server service
on the machine is reported and left as it is.

Running the line again moves the server to the source's current build and keeps the data folder,
the certificate, the pairings and the options it was installed with.

## Look after it

All commands are `~/.local/share/recce/server-app/recon-server <command>`.

| Command | Does |
|---|---|
| `status` | The service, address, TLS and pin, schema, members, render nodes (paired and live), jobs running and queued, the blobs' size and the free space |
| `update --from <source> [--pin P]` | Installs the source's build and restarts the service. A source on plain HTTP is taken only with `--insecure`: the download is a program this machine runs, and nothing protects it |
| `tls --enable [--dir D]` | Turns TLS on for a server that serves plain HTTP. It ends every login and prints a pairing code for your own Studio (so does the first start with TLS after one with `--no-tls`); restart the service, then pair each node again and invite each member again |
| `pair-code [--studio]` | A code for a render node, or with `--studio` for a Studio |
| `logins` | Every Studio's and node's login: id, name, created, last used |
| `logins revoke <login_id>` | Ends a Studio's login at once |
| `uninstall` | Removes the service and the program; the data folder stays, and its path and size are printed |

The log is `server.log` in the data folder.

## What members may take

A member stores at most 100 GB and has at most 20 unfinished jobs, unless you set other values in
Render nodes → Members. Nothing that arrives fills the disk below 2 GiB free: uploads, shares and
jobs are refused with a sentence until there is room.

A member who lost a machine gets "New invitation for this member…" there: joining with it ends the
old login and keeps the member's data.

## Who is logged in

Each pairing of a Studio or a node is a login on the server. The owner's Studios see them under
Render nodes → Members → "Studios with the owner's login", and remove any but their own. On the
server's machine:

```sh
~/.local/share/recce/server-app/recon-server logins
~/.local/share/recce/server-app/recon-server logins revoke <login_id>
```

A server run from a checkout takes `uv run recon server logins --dir <data folder>`, with `--port`
when it is not 8711.

Linking a Studio again to an address it already has ends the login it replaces. Retire the others
by hand, those above all that travelled over plain HTTP before TLS was turned on. A node's login
ends by unpairing the node, and a member's by removing the member. The owner's last Studio login
stays.

## Upgrades and going back

A build with a newer database schema copies the database to
`server.sqlite.before-schema<N>-<date>` in the data folder before it first opens it. A build older
than the database is refused, by `update` and by the installer, with nothing changed. To go back:
stop the service, copy that file over `server.sqlite`, remove `server.sqlite-wal` and
`server.sqlite-shm` if present, then install the older build. Work done since the copy is not in it.

## Render nodes

The server package carries no node build. A node takes its build from the Studio (the Render nodes
page) and pairs with this server; the installer prints that line with the source it came from.

Windows is not covered.
