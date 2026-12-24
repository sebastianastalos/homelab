# AGENTS.md

Instructions for AI agents working in this repository. Read only the other docs
your task needs ([doc map](#doc-map)). Concrete values – IPs, the domain, ports,
where credentials live – are in the private wiki in `docs/`, a separate
repository. **Read a topic's wiki page before working on it.** Its contents page
loads here on the server:

@docs/README.md

## What this is

The live configuration of a **single-node home server**: about thirty Docker
services on TrueNAS Scale, deployed as TrueNAS Custom Apps. A household depends
on it. There is no build, test suite, staging or local copy, so a change is
either correct or broken in production.

- Compose files are the source of truth. Paths are absolute and specific to
  this host.
- **Editing a file here changes the host immediately, but restarts nothing.**
  Don't leave the repo and the running containers different without saying so.
- Sessions normally run on the server as `truenas_admin`, with `docker` and
  `midclt` through passwordless `sudo`. Check with
  `hostname; which docker zfs midclt`. If they are missing, hand commands over.
  Never guess their output, or report a check made elsewhere as the state of
  the server.

## How to work with me

- **Interview me before you start.** Ask everything that changes what you build,
  in one batch, with a recommended option where you have one. Read the repo
  first: [ARCHITECTURE.md](ARCHITECTURE.md) already answers many questions. If
  you are about to write "I'll assume", ask instead.
- **Give me one step at a time** for anything longer than a couple of steps, and
  wait for the result. It often changes the next step.
- **Skip both** for typos, image tag bumps, fixes I have fully specified,
  release grabs, health checks, docs fixes and app updates I've approved. Do the
  whole job, then report once.
- **Always ask before** deleting data, pushing, or changing storage, networking
  or logins.
- **Build only what I asked for.** Tell me about anything else worth fixing
  rather than adding it.
- **Don't work around a permission prompt** by spelling the command differently.
  [.claude/settings.json](.claude/settings.json) allows read-only commands and
  makes the rest ask on purpose.

## Deploying

1. Edit `<app>/docker-compose.yml` and validate it, as CI will:
   `docker compose -f <app>/docker-compose.yml config --quiet`
2. Commit and push to `main`. **Any push that changes a `docker-compose.yml`
   deploys to the live system**, so confirm with me first.
3. The [deploy workflow](.github/workflows/deploy.yml) snapshots the app's data,
   downloads the image, restarts the app and waits for it to be healthy. If the
   new version never started, it puts the old one back.

**These apps are skipped**, so a push looks successful and changes nothing:
`caddy`, `tailscale`, `immich`, `github-runner`, `cadvisor`, `actual-flow`,
`trading212`, `showtime`. Redeploy them by hand, in the Apps UI or with
`sudo midclt call --job app.redeploy <app>`.

**New app:** run `scripts/new-app.sh <app>`, edit the compose file it creates,
then run it again to validate, register and check the app. Still by hand: `.env`
(mode 600, copied to 1Password), a Caddyfile block and reload, `chown -R 950:950`
on config folders, and the commit.

## Hard rules

- **Never commit a `.env` or print its values.** Check that a key is set, not
  what it is. Keys with dummy values go in `.env.example`, and every `${VAR}` in
  a compose file must be there or CI fails.
- **Never run `docker compose up` in an app's folder.** It detaches the app from
  TrueNAS, and later updates silently do nothing
  ([how to spot and fix it](ARCHITECTURE.md#known-rough-edges-and-open-questions)).
- **Never split `storage/mediadata` into separate datasets.** Imports are
  hardlinks, which only work inside one
  ([why](ARCHITECTURE.md#storage-and-the-hardlink-constraint)).
- **Keep `group_add: "107"` and `/dev/dri` on Jellyfin.** That is this host's
  `render` group, and hardware transcoding needs it.
- **Leave Renovate automerge off.** Every update is reviewed and merged by hand.
- **Leave runtime folders gitignored** (`*/config/`, `*/data/`, databases, logs).
  Edits inside them aren't tracked.
- **Diagnose by reading.** Don't add write calls or privileges to find a cause.
  Undo anything you changed as a test, and say so.
- **Never invent a port, path or GID.** Look it up, or say you didn't check.

## Things that catch you out

- **The Caddyfile must be edited in place.** It is a single-file mount, so an
  editor that saves by replacing the file, `git pull` or `git checkout` leaves
  Caddy reading the old one, and `caddy reload` says `"config is unchanged"`.
  Compare `stat -c %i` on the host with
  `sudo docker exec caddy stat -c %i /etc/caddy/Caddyfile`. Restarting Caddy
  fixes it, and drops every site for a few seconds.
- **`/home` can't run programs** (`noexec`), and a TrueNAS upgrade replaces
  `/usr`, `/etc` and `/var/lib`. Keep anything permanent on a pool under `/mnt`.
- **A "busy" dataset** is usually held by a container that mounts `/mnt/app`.
  Trust `sudo grep -l "<path>" /proc/*/mounts`, not the TrueNAS warning.
- **The TrueNAS UI is on ports 81 and 444**, because Caddy has 80 and 443.
- **Search with `git grep`**, which skips the databases and logs in the
  gitignored folders.

## Style

- British English. Link to files rather than naming them in backticks.
- Match the existing compose files: absolute paths, pinned image tags,
  `restart: unless-stopped`, and `container_name` matching the folder.
- Variables go in `env_file: .env`, not `environment:`, except `PUID` and `PGID`
  defaults. LinuxServer.io containers run as 950:950, and Seerr as 1000.
- Keep comments in compose files short or leave them out. Reasons belong in
  ARCHITECTURE.md.

## Commits

[Conventional Commits](https://www.conventionalcommits.org):
`<type>(<optional scope>): <description>`. Use the imperative, with no capital
or full stop. The scope is an app or area, never an issue number.

| Type | For |
| --- | --- |
| `ops` | deployment, CI, monitoring, backups, host configuration |
| `build` | image versions and dependency pins |
| `feat` | a new service or capability |
| `fix` | a wrong path, port, permission or flag |
| `docs` | documentation only |
| `refactor`, `perf`, `style` | no change to what runs; speed or resource use; formatting |
| `chore` | maintenance. `chore(deps)` is Renovate's. |

- A breaking change takes `!` before the colon, and a `BREAKING CHANGE:` footer
  if it needs explaining.
- **No `Co-Authored-By` trailer and no "generated with" footer**, in commits or
  pull requests.

## Doc map

| Document | Read it for |
| --- | --- |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Design decisions, their reasons, and TrueNAS and ZFS details. Read the section for whatever you are changing. |
| [README.md](README.md) | A short overview for people |
| `docs/` | The private wiki: how each app and the server are set up, common tasks and fixes |
| `<app>/.env.example` | The settings an app takes |

A change that makes a doc wrong isn't finished until the doc is updated. For
README.md, ARCHITECTURE.md and this file, **list the exact edits and ask first**.
Keep the reasoning in ARCHITECTURE.md, dead ends included: it stops them being
tried again. Private values never go in these files, because this repository is
public.
