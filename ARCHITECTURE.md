# ARCHITECTURE.md

How this homelab is put together and **why** – the decisions, the constraints
that forced them, and the things that were tried and reversed. It describes what
exists today, not a plan.

Concrete values (IP addresses, the real domain, port numbers, credential
locations) are deliberately not repeated here. They live in the private wiki
in `docs/`, in [caddy/config/Caddyfile](caddy/config/Caddyfile) for
anything reverse-proxied, and in each app's compose file.

---

## The shape of the system

One machine. A UGREEN DXP4800 Pro with an Intel i3-1315U and 32GB of DDR5,
running TrueNAS Scale with UGOS removed. Roughly thirty Docker services, each
deployed as a **TrueNAS Custom App** wrapping a compose file from this repo.

Three storage pools, each with a distinct job:

| Pool | Hardware | Holds |
|---|---|---|
| `storage` | 2 × 8TB IronWolf Pro ZFS mirror | `mediadata` – the media library and all downloads – plus Immich's photos and backups |
| `app` | Samsung 980 Pro NVMe, single disk | `ix-apps` (Docker runtime) and one config dataset per service |
| `boot-pool` | Samsung 970 Pro | TrueNAS itself and its system dataset, kept off `storage` so idle hard drives see no writes |

The repo root **is** `/mnt/app`, so each service's directory in git is the same
directory the container mounts its config from. There is no build or copy step
between the repo and the running system.

### Why Custom Apps with the include method

TrueNAS Scale offers a catalogue of one-click apps. This repo does not use it.
Every service is a Custom App whose entire configuration is:

```yaml
include:
  - /mnt/app/<app>/docker-compose.yml
```

That one indirection is what makes the rest of the setup possible. TrueNAS still
owns container lifecycle, so the Apps UI, its health reporting and its restart
handling all keep working – but the actual definition is a plain compose file in
git, editable by any tool, reviewable in a PR, and updatable by Renovate. The
catalogue's own apps hide their configuration behind a form, which neither
version-controls nor diffs.

The alternatives were considered and rejected: running `docker compose` directly
under a systemd unit means TrueNAS no longer knows the containers exist and an
OS upgrade can disrupt the daemon underneath them; managing stacks in Portainer
gains a nicer API but moves lifecycle out of TrueNAS entirely.

**Consequence to be aware of:** because TrueNAS wraps each compose file in its
own project namespace (`ix-<app>`), containers from different apps are on
different Docker networks and cannot resolve each other by service name. This is
why cross-service references use the host's LAN address rather than a container
name – see [Ingress](#ingress-caddy-and-tls).

---

## Storage and the hardlink constraint

**`storage/mediadata` is a single ZFS dataset.** Inside it, `media/` and `data/`
are plain directories:

```
mediadata/
  media/{movies,tvshows,anime}
  data/torrents/{complete,incomplete}/{tv,movies,anime}
  data/usenet/{complete,incomplete}/{tv,movies,anime}
```

This is the most important structural decision in the repo, and the easiest to
break by "tidying up". Hardlinks cannot cross a ZFS dataset boundary. Keeping
downloads and the library in one dataset means Sonarr and Radarr import by
creating a hardlink: instant, and consuming no additional space, while the
torrent stays seedable. Split `media/` and `data/` into two datasets – the
obvious-looking improvement, since it would allow separate snapshot policies –
and every import silently becomes a full copy. Disk use roughly doubles and
imports take as long as the file takes to write.

Every app that touches media mounts the same two paths, so the mappings between
them are identity: `/media` and `/data`. Bazarr shares Sonarr and Radarr's
`/media`, which is why no path mapping is needed between them.

Verify a hardlink survived an import by comparing inode numbers – matching first
column means one file, two names:

```bash
ls -li /mnt/storage/mediadata/data/torrents/complete/<cat>/<file> \
       /mnt/storage/mediadata/media/<type>/<title>/<file>
```

### Why the pools are split this way

Media lives on the mirror because it is bulk data that must survive a disk
failure and does not need speed. App state lives on the single NVMe because
container startup, database writes and the Docker overlay are latency-sensitive,
and because that state is *rebuildable*: the compose files are in git and
anything irreplaceable is on the mirror. A single-disk pool is an accepted risk
for data that can be reconstructed, not a mistake.

Each service gets **its own dataset** under `app/`, rather than directories in
one dataset, purely for snapshot granularity – so a single service can be rolled
back without touching the others.

---

## Egress: no VPN boundary any more

> **Removed 2026-08-26.** `gluetun` and `qbittorrent` were deleted along with
> six other unused apps. Torrenting is no longer part of this stack; SABnzbd
> over Usenet is the only download path. The reasoning below is kept because it
> explains a structural constraint worth knowing if a VPN-routed container is
> ever reintroduced.
>
> **Reintroduced 2026-09-27 for a different job:** `gluetun` now carries a
> ProtonVPN tunnel for a Tailscale exit node (a userspace Tailscale sidecar in
> its namespace). Dispatcharr shares that namespace too, so everything it fetches
> leaves through the tunnel, or not at all if the tunnel is down.

`gluetun` held a ProtonVPN WireGuard tunnel and was the only container with
`NET_ADMIN` and `/dev/net/tun`. qBittorrent routed its entire network stack
through it with `network_mode: "container:gluetun"`.

That consequence was structural, not cosmetic: a container sharing another's
network namespace has **no namespace of its own**, so it cannot declare
`ports:`. Its web UI had to be published on the Gluetun container instead,
which is why Gluetun's compose file exposed ports that had nothing to do with
Gluetun. If Gluetun stopped, qBittorrent stopped being reachable – the intended
failure mode, since it also meant it could not leak traffic outside the tunnel.

**Prowlarr used to be routed this way and no longer is.** Commit `ae5e6e9` moved
it off the Gluetun network and gave it its own `9696`. The rationale was not
recorded in the commit; the practical effect is that indexer traffic leaves over
the host's normal connection.

SABnzbd deliberately never went through the VPN. Usenet is fetched over SSL
from paying providers; there is no peer exposure to hide, and routing it through
a tunnel would only cap throughput.

SABnzbd uses one usenet provider. The others configured there are switched off
on purpose. Details are in the private docs, not here.

---

## Ingress: Caddy and TLS

Caddy terminates HTTPS on 80 and 443, issuing certificates from Let's Encrypt
through a **Porkbun DNS-01 challenge**. DNS-01 is the point: it needs no inbound
port open to the internet, which suits a system reachable only over the tailnet.

**There is no wildcard certificate**, despite what earlier notes claimed.
`acme_dns porkbun` is set globally but every hostname has its own site block and
therefore its own certificate. The practical consequence is that a newly added
hostname needs a fresh DNS-01 issuance and takes 15–60 seconds before it starts
serving, rather than working the instant Caddy reloads.

Freeing 80 and 443 for Caddy required moving the **TrueNAS web UI to 81 and
444**. Anything that appears to point at an odd TrueNAS port is correct.

Each service gets a subdomain block in [the Caddyfile](caddy/config/Caddyfile)
reverse-proxying to **the host's LAN address and the service's published port**,
not to a container name. That looks wrong at first glance and is deliberate:
Caddy runs in its own `ix-caddy` project namespace and cannot resolve containers
belonging to other apps (see
[Why Custom Apps](#why-custom-apps-with-the-include-method)). Going out to the
host and back in is the simplest thing that works across every service.

Jellyfin's block sets `header_up Host {upstream_hostport}`, so Jellyfin sees its
own address as the Host header rather than the public hostname.

**Two earlier ingress attempts have both been removed.** Nginx Proxy Manager
came first and was superseded by Caddy; it lingered as a dead secondary proxy
(unable even to bind 80, which Caddy owns) and was deleted on 2026-08-26.
**Tailscale Serve** was also used for this and has been reset – no longer part
of the ingress path, though its state volume persists so the command still
works if needed.

---

## DNS and remote access

**AdGuard Home uses `network_mode: host`.** On a bridge network it would see
every query as coming from the Docker gateway, making per-client filtering and
query logs useless. Host networking gives it real client addresses. The cost is
that its web UI had to move off port 80 to avoid colliding with the reverse
proxy.

**NextDNS is the only global nameserver** in the Tailscale admin console, with
"Override local DNS" enabled and the nameserver marked "Use with exit node", so
filtering applies to every device on the tailnet, including devices routing
through the VPN exit node. Two reasons for the move: with several global
nameservers listed, devices use whichever answers, so filtering was
hit-and-miss; and a hosted resolver keeps filtering when the NAS is down.

**The service domain is on the NextDNS allowlist.** Its wildcard record points
at a Tailscale address (`100.64.0.0/10`), and NextDNS's DNS-rebinding
protection blocks any public name that resolves into a private range, answering
`0.0.0.0` for every service. Allowlisting the domain skips that check for it
alone, so rebinding protection stays on for everything else. A plain query to
NextDNS's anycast address carries no profile and never shows the block; test
through the profile's own DoH URL.

For one day AdGuard kept a split-DNS route for the service domain, which hid
the rebinding block. Removing the route exposed it, the allowlist fixed it, and
AdGuard was stopped (2026-11-11). It only ever forwarded that domain, with no
rewrites, so nothing else depended on it. Rollback is to start it and re-add
the split route marked "Use with exit node". Showtime has since taken the port
AdGuard's web UI used, so one of the two has to move first.

Previously AdGuard was the tailnet-wide filter, set as a global nameserver
alongside public resolvers. Exit-node traffic bypassed it entirely, because a
device on an exit node sends all DNS to the exit node unless a nameserver is
marked for exit-node use.

**Tailscale provides all remote access; no ports are forwarded from the
internet.** It also acts as a **subnet router**, advertising the home LAN range
so tailnet devices can reach local addresses directly. That has a non-obvious
benefit: while AdGuard was in use, Tailscale's split-DNS entry for the local
domain could point at AdGuard's *LAN* address rather than its tailnet address,
because subnet routing makes the LAN reachable from everywhere on the tailnet.

Service DNS is a wildcard A record pointing at the NAS's **Tailscale** address,
so `<service>.<domain>` resolves publicly but only routes for tailnet members.

**The tailnet access policy is managed from git, in a separate private repo,**
because it names people and addresses. Pull requests run Tailscale's own policy
tests, and merging to `main` applies it. The workflow runs on GitHub's runners
rather than the NAS, so access can still be fixed when the NAS is down. It signs
in with a short-lived token, so there is no key to store.

---

## Hardware transcoding

Jellyfin gets `/dev/dri:/dev/dri` and `group_add: "107"`. GID 107 is the
`render` group **on this host specifically** – confirm with
`getent group render` before assuming it carries to another machine. Without the
group membership the device node is present but unusable, which presents as
software transcoding with no error.

Immich's `immich-server` gets the same two lines. That only exposes the device;
Immich uses it once Administration → Settings → Video Transcoding → Hardware
Acceleration is set to Quick Sync, which is stored in Immich's database rather
than the compose file. On failure Immich falls back to software silently, so
"without hardware acceleration" in its log is the sign that it is not working.

The i3-1315U is 13th-gen Raptor Lake, and its Quick Sync block **encodes H.264
and HEVC only**. It can *decode* AV1 but not encode it, so "Allow encoding in
AV1 format" must stay unticked in Jellyfin's transcoding settings; ticking it
produces failed transcodes rather than a graceful fallback.

---

## The media pipeline

Request and automation front ends (Seerr, Autobrr) feed the
Servarr apps, which hand work to the download clients and import the results
into the library by hardlink.

Path conventions matter more than they look, because they are what makes the
hardlinks land in the same dataset:

| Component | Paths |
|---|---|
| Jellyfin | media at `/data/media/{movies,tvshows,anime}` |
| Sonarr root folders | `/media/tvshows`, `/media/anime` |
| Radarr root folder | `/media/movies` |
| SABnzbd | complete `/data/usenet/complete/<category>`, incomplete `/data/usenet/incomplete` |

Download categories are `tv`, `movies` and `anime` in SABnzbd. The
`data/torrents` tree remains on disk but nothing writes to it since qBittorrent
was removed. Profilarr manages quality and custom
format definitions across Sonarr and Radarr so they do not drift apart.

---

## Why bank sync goes through a paid aggregator

Reading bank account data in the UK is a regulated activity, so the providers
come in two shapes: business-facing, where you need a company and a contract, and
consumer-facing, where the vendor holds the licence and you are simply a
customer. Every free do-it-yourself route lands in the first group.

The options were checked in turn and closed off. **GoCardless** stopped accepting
new Bank Account Data accounts in July 2025, which removes the route Actual's own
documentation still leads with. **TrueLayer** grants live credentials only after
business verification and a sales conversation; a sandbox client ID reaches mock
banks and nothing else. **Enable Banking** is the one provider that explicitly
permits individual non-commercial use through its restricted mode, but its
documented markets are 30 EEA countries and the UK is not among them.

That leaves a consumer aggregator. **Lunch Flow** holds the GoCardless
relationship and re-exposes accounts over its own REST API, which is why it works
without a company behind it — and why it costs about $35 a year. The trade is
worth stating plainly: a third party holds read access to the bank connection,
and the UK route depends on their GoCardless account continuing to exist. The
sync tool itself runs here and pulls from them, so nothing needs inbound access
to the NAS, and the Actual server password never leaves the host.

The alternative, if that trade ever stops being acceptable, is CSV export from
the bank and a manual import — free, unglamorous, and immune to all of the above.

---

## Monitoring and observability

Prometheus scrapes itself, node-exporter for host OS metrics, cAdvisor for
per-container resource use and Dispatcharr's exporter plugin. Grafana reads from
Prometheus and from Loki. Promtail discovers containers through the Docker socket
(`docker_sd_configs`) and labels logs by container name, so new services appear
in Grafana without configuration.

Prometheus config is at
[prometheus/config/prometheus.yml](prometheus/config/prometheus.yml) and
hot-reloads without a restart:

```bash
curl -X POST http://<nas-lan-ip>:9090/-/reload
```

Uptime Kuma does availability checks and pushes alerts through **Pushover**. A
self-hosted ntfy server was removed on 2026-10-11: Uptime Kuma had moved to
Pushover and the arr apps notify through Helmarr, so nothing was publishing to it
any more. Monitors are configured by hand. **autokuma** used to create them from
`kuma.*` labels in the compose files, but it could not log in to Uptime Kuma 2.x
and was removed on 2026-09-05. The labels are still there and do nothing.
healthchecks.io sits outside the house as a dead man's switch for the case where
the NAS itself is down and none of the above can report anything.

Scrutiny reads drive S.M.A.R.T. data and runs privileged because it needs raw
block-device access. Dozzle gives a live log view without going through Grafana.
Jellyfin playback statistics live in Tracearr. Jellystat (with its own bundled
Postgres) did the same job until its history was imported into Tracearr; it was
removed on 2026-10-18 to free RAM.

### The graphite-exporter dead end (removed)

Worth recording so it is not re-attempted. **graphite-exporter was deleted on
2026-08-26**, along with Prometheus' scrape job for it; TrueNAS' own Reporting →
Graphite target should be turned off too. TrueNAS Scale can export metrics in
Graphite format, so graphite-exporter was deployed to bridge them into
Prometheus, with a mapping config stripping the `scale.truenas.` prefix. It
worked, and community dashboard **19661 still did not**, because TrueNAS emits
netdata-shaped metric names that do not match that dashboard's queries. Dashboard
1860 (Node Exporter Full) works out of the box from node-exporter alone, and the
TrueNAS-specific panels that were wanted now live in a hand-built dashboard at
[grafana/dashboards/truenas.json](grafana/dashboards/truenas.json).

### Tracearr, and why its stream map needs help

Tracearr monitors Jellyfin sessions. Two things about it are non-obvious:

- It uses **Docker named volumes rather than bind mounts**, because the
  supervised image bundles PostgreSQL and Redis internally and does not tolerate
  bind-mounted data directories. This is the one service that breaks the
  repo-wide bind-mount convention. The exception is its backups folder, which is
  bind-mounted from `/mnt/app/tracearr/backups`. The volumes sit in `ix-apps`,
  which the nightly copy of the `app` pool leaves out, so this is how
  Tracearr's history gets into that copy.
- Because it sits behind Caddy it needs `TRUST_PROXY=true`, and for its stream
  map to geolocate anything, **Jellyfin must list the Docker gateway address of
  Tracearr's network under Known Proxies**. Without that, every session records
  Caddy's internal address. Even correctly configured, local streams never
  appear on the map by design, and remote streams over Tailscale show a CGNAT
  address that does not geolocate anywhere real.

---

## How a change reaches the host

```
Renovate opens a PR  ──┐
                       ├──► review + manual merge ──► push to main
you edit a compose ────┘                                   │
                                                           ▼
                                      Deploy workflow (self-hosted runner)
                                                           │
                                    truenas-app.py over the WebSocket API
                                                           │
                                         snapshot the app's datasets
                                                           │
                                         copy compose into /mnt/app/<app>/
                                                           │
                                         app.pull_images → app.update
                                                           │
                                         wait until healthy, or undo
```

The runner is a container **on the NAS itself**, connecting outbound to GitHub,
so no inbound port is needed. It has direct filesystem access to `/mnt/app`,
which is what lets the deploy step be a file copy plus an API call rather than a
remote transfer.

**The image is downloaded before the app is touched,** because `app.update` runs
`docker compose down` before `up`. When the pull happened inside `up`, a failed
download – a registry rate limit, in one case – left the app off.

**Undo stops once the new version has run.** If no new container ever started,
the previous compose file goes back and the old version is started again. If one
did, it may already have migrated its database, which the old version might not
open, so the app is left alone and an alert names the snapshot taken just before
the deploy. What counts as the previous file is the last one that deployed
successfully (kept in `/mnt/app/.deploy/`), or the one from git, and only if its
images match what was running.

App secrets live in **hand-maintained `.env` files on the host** – gitignored,
mode 600, owned by the app user – with a human-readable copy in 1Password as
break-glass. The deploy workflow copies the compose file and leaves `.env`
alone; each app's committed `.env.example` lists its keys with dummy values so
the Validate workflow can still exercise every `${VAR}`.

**History: Infisical, 2026-10-18 to 2026-10-25.** For a week, app secrets came
from a **self-hosted Infisical** at `infisical.<domain>`, and it is worth
recording how that worked and why it went. An app opted in with a
`.env.infisical` holding a folder path; the deploy job logged in once with a
read-only machine identity and `infisical export`ed that folder into `.env`,
through a temp file with a non-empty check so a failed export never truncated a
working `.env`, and installed it mode 600 owned by the app user. The CLI was
fetched per run and pinned by hash (one composite action shared by deploy and
the canary), because the runner container mounts only `/mnt/app`. The machine
identity had the built-in Viewer role across all environments: a prod-only
custom role is paywalled on the self-hosted free tier. Apps excluded from the
deploy rendered their `.env` by hand from the same folder.

A scheduled **canary** ran weekly on the self-hosted runner: Infisical had to
answer its status endpoint, and the deploy identity had to log in and export a
known folder (it reported a key count, never values), so a broken credential
surfaced on a Monday morning rather than mid-deploy – and a dead runner failed
it too.

**Bootstrap secrets stayed out of Infisical.** Caddy's DNS-challenge key,
Tailscale, the GitHub runner and Infisical's own encryption key sat on the path
*to* Infisical – without them it was unreachable or unreadable – so they were
always hand-made `.env` files with a break-glass copy. That is now simply how
every app works.

**Why it was retired.** Infisical's server, Postgres and Redis together used
about 735 MB of RAM on a 16 GB box that had under 1 GB free, to hold the
secrets of three apps (gluetun, teamarr, trading212). It also added a service
to upgrade and back up, an `ENCRYPTION_KEY` whose loss would make every stored
secret unreadable, and a dependency in the deploy path. With so few secrets the
central store bought little that hand-made `.env` files plus 1Password did not
already give, so it was removed rather than tuned. The 1Password service
account was deliberately *not* brought back: nothing needs to render secrets
automatically any more. Revisit a secrets store if many more apps gain real
secrets. RAM is no longer the argument against it since the upgrade to 32 GB.

**History: 1Password, until 2026-10-18.** Secrets used to come from
**1Password via a service account**, referenced as
`op://Homelab/<item>/<field>` in committed `.env.tpl` files and rendered with
`op inject`. A scheduled workflow exercised those references weekly, so a
broken service-account token was discovered on a Monday morning rather than
during an outage. Infisical was piloted alongside it and then replaced it,
because the homelab self-hosts everything it reasonably can; it runs on the NAS
and is reachable only over Tailscale. The weekly check had stayed on 1Password
during the pilot only because it ran on a GitHub-hosted runner, which cannot
reach a Tailscale-only Infisical; moving it to the self-hosted runner removed
that constraint. The 1Password subscription is kept, but only as human-read
break-glass – no automation reads it.

**Renovate automerge is off by design.** It covers both compose image tags and
GitHub Actions versions, and every PR is read before merging – an image bump on
a live media server is not a change worth applying unattended.

### Exclusions, and why each is excluded

`caddy`, `tailscale`, `immich`, `github-runner`, `cadvisor`,
`actual-flow`, `trading212` and `showtime` are skipped by the deploy workflow.
The reasons fall into four groups: services whose restart would sever the
connection the deploy is travelling over (`tailscale`, `github-runner`), services other
containers depend on for ingress (`caddy`), multi-container apps bundling their
own database, where an unattended `pull_images(redeploy: true)` risks restarting
an app server against a database mid-migration (`immich`; `jellystat` and
`infisical` were excluded for the same reason until they were removed), and apps whose image is
built on the host and exists in no registry, so `pull_images` has nothing to pull
(`actual-flow`, `trading212`, `showtime`).

The list is matched on exact, space-delimited names. It previously used
`grep -w`, which treats a hyphen as a non-word character: adding `actual-flow`
silently excluded `actual` too, and that app's deploys began passing while doing
nothing. Any app whose name is a prefix of a longer excluded one would have hit
the same trap.

An excluded app run with a one-shot `docker run --env-file` (trading212) needs
its `.env` values unquoted: `--env-file` passes quotes through literally where
compose strips them.

---

## How agents reach the system

Agents run **on the TrueNAS host**, over SSH (Termius, Orca) or as Claude Projects
threads through a Remote Control service, where `docker`, `zfs` and `midclt` all
work. Until 2026-10-18 there was a second place: the
code-server container, a sandbox with no `docker`, `zfs` or `midclt` and
password-gated `sudo`, where an agent could edit this repo but not observe or
change the running system. It was removed to free RAM once editing had moved to
SSH clients.

Claude Code is installed on the host under `/mnt/app/.claude-home/`, with
`~/.claude` and `~/.local` symlinked into it, because `/home` is `noexec`.
A TrueNAS upgrade carries `/home` over but replaces `/usr`, `/etc` and
`/var/lib`. Its git identity and SSH key are repo-local and on the NVMe, so they
don't depend on the boot drive.

That SSH key is a **repository deploy key with write access**, not an account
key, so its blast radius is this repo alone.

---

## Known rough edges and open questions

- **Every `app.update` call was silently failing.**
  [truenas-app.py](scripts/truenas-app.py) passed `custom_compose_config` a
  string, where the API types that parameter as an **object** – the string form
  is a separate parameter, `custom_compose_config_string`. The call was rejected
  on every deploy, and the script printed the error without exiting, so
  `app.pull_images(redeploy: true)` was doing all the real work. Deploys
  succeeded by accident: the stored config is always the same `include:` line, so
  a redeploy picks up the freshly-copied file regardless. Now fixed, and API
  errors exit non-zero.
- **Nothing used to wait for the jobs it started.** `app.update`,
  `app.pull_images` and `app.create` all return a job ID immediately, so a green
  workflow only meant the API had accepted the request: a pull that failed on a
  bad image tag still reported success. [truenas-app.py](scripts/truenas-app.py)
  and [new-app.sh](scripts/new-app.sh) now both poll `core.get_jobs` until the
  job finishes, and exit with an error if it failed. This was also blamed
  for the Apps UI showing "stopped" after an API-driven deploy – wrongly, see below.
- **An app whose container sits in the wrong compose project is invisible to
  TrueNAS, permanently.** TrueNAS manages each app in the project `ix-<app>`;
  running `docker compose up -d` from inside `/mnt/app/<app>/` instead creates
  the project `<app>`, because Compose takes the name from the directory. The
  container runs fine and serves traffic, but TrueNAS sees an empty `ix-<app>`
  and reports the app `STOPPED` – and Start can never recover it, because the
  container name is already taken:

  ```
  Conflict. The container name "/dozzle" is already in use by container "87b9177e…"
  ```

  It is silent in the worst way: `app.pull_images(redeploy: true)` targets the
  empty project, succeeds, and changes nothing, so **image bumps stop applying
  without failing**. `dozzle` was orphaned this way on 2026-05-22 while the
  deploy workflow was being built, and sat 15 Renovate versions behind
  (`v10.6.0` against `v10.6.15`) until 2026-08-11. The deploy workflow was
  never at fault – it only copies the file and calls the API. Diagnose by
  comparing `docker ps -a --format '{{.Names}}\t{{.Label
  "com.docker.compose.project"}}'` against `app.query`: a bare project name
  where every other app carries `ix-` is the tell. Fix with `docker stop`,
  `docker rm`, `midclt call app.start <app>`, then remove the orphaned
  `<app>_default` network. `truenas-app.py` now guards against a recurrence by
  failing when an app reports zero containers after a redeploy.
- **There is no swap.** With 16 GB of RAM, until November 2026, under 1 GB was
  free and a few hundred MB of growth triggered the global OOM killer, which
  picks a victim by score rather than by cause: on 2026-10-25 it killed Radarr
  when `immich-machine-learning` was loading models. That service runs with
  `oom_score_adj: 500` so it is killed first and Immich retries the job. A
  memory limit would not have helped: it peaked at about 1 GB, well under any
  workable cap. The fix was more RAM, now 32 GB; the setting stays as insurance.
- **The NVMe holding `app` occasionally fails to enumerate after a restart,**
  taking every app with it. The pool and data are intact – the drive simply did
  not come back. A **cold shutdown and power-on** fixes it; a warm restart does
  not. Diagnose with `zpool status`, `zpool import`, `lsblk`, `nvme list`.
- **`scripts/sync-repo.sh` is now redundant.** It existed to pull over HTTPS
  because the host had no SSH key; the host has one now and plain `git pull`
  works. Left in place rather than removed as a side effect.
- **`.claude/settings.local.json` is stale** – three dozen single-use command
  approvals from past sessions, including specific GitHub Actions run IDs. Dead
  weight rather than harmful.
- **UGREEN front-panel LEDs depend on a third-party kernel module** rebuilt on
  boot via a TrueNAS init script, with state on the HDD pool. The driver is
  `led-ugreen`, not UGREEN's own, so colour conventions differ from UGOS.
- **Custom app icons are set outside this repo**, by editing
  `metadata.yaml` under TrueNAS's own app config directory. Invalid YAML there
  drops the app from the UI until fixed and middleware is restarted.
  [new-app.sh](scripts/new-app.sh) makes the edit safely; prefer it to doing it
  by hand.

---

## Service map

Grouped by role. Port assignments are in
[caddy/config/Caddyfile](caddy/config/Caddyfile) and the private wiki rather than
duplicated here.

| Role | Services |
|---|---|
| Media serving | Jellyfin, Tracearr |
| Media automation | Sonarr, Radarr, Prowlarr, Bazarr, Profilarr, Autobrr, Seerr |
| Download clients | SABnzbd |
| Live TV | Dispatcharr, Teamarr |
| Networking | Tailscale, Gluetun, NextDNS, Caddy (AdGuard Home stopped) |
| Monitoring | Prometheus, Grafana, Loki, Promtail, node-exporter, cAdvisor, Scrutiny, Dozzle, Uptime Kuma, Speedtest Tracker |
| Photos | Immich |
| Finance | Actual Budget, actual-flow, trading212 |
| Home | Homebridge, Showtime, atvloadly |
| Tooling | Homepage, github-runner |
