[![Gitleaks](https://github.com/sebastianastalos/homelab/actions/workflows/gitleaks.yml/badge.svg)](https://github.com/sebastianastalos/homelab/actions/workflows/gitleaks.yml)
[![Deploy](https://github.com/sebastianastalos/homelab/actions/workflows/deploy.yml/badge.svg)](https://github.com/sebastianastalos/homelab/actions/workflows/deploy.yml)
[![Lint](https://github.com/sebastianastalos/homelab/actions/workflows/lint.yml/badge.svg)](https://github.com/sebastianastalos/homelab/actions/workflows/lint.yml)

<div align="center">

# homelab

My homelab runs entirely on a **UGREEN DXP4800 Pro** - UGOS replaced with TrueNAS Scale for full control over storage and services.

Everything is containerised and managed with Docker Compose. Renovate keeps services updated by opening PRs for new image versions. A self-hosted GitHub Actions runner on the NAS automatically deploys changes when PRs are merged. Gitleaks scans every push for leaked secrets, and a YAML lint check catches config mistakes before they land.

</div>

| Hardware | OS | Tools | Networking | Misc Automations |
| --- | --- | --- | --- | --- |
| [![UGREEN](https://img.shields.io/badge/-UGREEN_DXP4800_Pro-black?logo=ugreen&logoColor=white)](https://nas.ugreen.com) | [![TrueNAS](https://img.shields.io/badge/-TrueNAS_Scale-black?logo=truenas)](https://www.truenas.com/truenas-scale/) | [![Docker](https://img.shields.io/badge/-Docker-black?logo=docker)](https://www.docker.com/) [![Renovate](https://img.shields.io/badge/-Renovate-black?logo=renovate)](https://docs.renovatebot.com/) [![1Password](https://img.shields.io/badge/-1Password-black?logo=1password)](https://1password.com/) | [![Tailscale](https://img.shields.io/badge/-Tailscale-black?logo=tailscale)](https://tailscale.com/) [![Caddy](https://img.shields.io/badge/-Caddy-black?logo=caddy)](https://caddyserver.com/) | [![GitHub Actions](https://img.shields.io/badge/-GitHub_Actions-black?logo=githubactions)](https://github.com/features/actions) |

## **Security & Networking**

App secrets live in gitignored `.env` files on the host, with break-glass copies in a password manager. Tailscale provides secure remote access with no open ports. All services are exposed exclusively over the tailnet, with all tailnet DNS, filtering included, handled by NextDNS (set tailnet-wide in Tailscale). Caddy terminates HTTPS using per-hostname Let's Encrypt certificates obtained via Porkbun DNS challenge. The tailnet access policy is also managed through git: tested on every pull request and applied on merge.

## **Monitoring & Observability**

I use a combination of Grafana, Prometheus, Loki and Promtail to collect and visualise system metrics and logs. This gives full visibility into the infrastructure and helps detect issues proactively.

- **Prometheus** – metrics collection, scraping node-exporter and cAdvisor
- **Grafana** – dashboarding and visualisation
- **Loki + Promtail** – centralised log aggregation from all Docker containers
- **Node Exporter** – host OS metrics (CPU, memory, disk, network)
- **Scrutiny** – drive S.M.A.R.T. health monitoring
- **Dozzle** – real-time Docker log viewer
- **cAdvisor** – per-container CPU, memory, network and disk I/O metrics
- **Uptime Kuma** – service uptime monitoring with Pushover notifications
- **healthchecks.io** – external dead man's switch if the NAS goes offline entirely

<details>
<summary><strong>Hardware</strong></summary>

| Name    | Device             | CPU            | RAM       | Storage                              |
| ------- | ------------------ | -------------- | --------- | ------------------------------------ |
| truenas | UGREEN DXP4800 Pro | Intel i3-1315U | 32GB DDR5 | 2 × Seagate IronWolf Pro 8TB (ZFS mirror, 8TB usable) |

Front-panel LEDs restored via [install_ugreen_leds_controller](https://github.com/0x556c79/install_ugreen_leds_controller).

</details>

<details>
<summary><strong>Services</strong></summary>

| Service | Description |
| --- | --- |
| **Jellyfin** | Media server with Intel Quick Sync hardware transcoding |
| **Immich** | Self-hosted photo backup and management |
| **Sonarr** | TV show & anime library management |
| **Radarr** | Movie library management |
| **Prowlarr** | Indexer manager |
| **Profilarr** | Quality profile manager for Sonarr/Radarr |
| **Bazarr** | Subtitle manager for Sonarr/Radarr |
| **SABnzbd** | Usenet client |
| **Seerr** | Media request portal |
| **Tracearr** | Media server monitoring |
| **AdGuard Home** | Former DNS filter, stopped (replaced by NextDNS) |
| **Tailscale** | Remote access mesh VPN |
| **Gluetun** | VPN tunnel that other containers share for their network |
| **Dispatcharr** | Live TV stream proxy and guide (EPG) manager |
| **Teamarr** | Football and F1 match channels and guide data for Dispatcharr |
| **deunhealth** | Restarts containers that share Gluetun's network if they go unhealthy |
| **Homepage** | Services dashboard |
| **Prometheus** | Metrics storage |
| **Grafana** | Metrics dashboards |
| **Node Exporter** | Host metrics exporter |
| **Loki** | Log aggregation |
| **Promtail** | Log collector for Docker containers |
| **Dozzle** | Real-time Docker log viewer |
| **Scrutiny** | Hard drive S.M.A.R.T. health monitoring |
| **Autobrr** | Torrent automation |
| **Caddy** | HTTPS reverse proxy with Let's Encrypt via Porkbun DNS |
| **GitHub Runner** | Self-hosted GitHub Actions runner |
| **cAdvisor** | Docker container metrics exporter |
| **Uptime Kuma** | Service uptime monitoring |
| **Speedtest Tracker** | Scheduled broadband speed tests |
| **Homebridge** | HomeKit bridge for smart lights |
| **Showtime** | Cinema watchlist page with new-film alerts |
| **atvloadly** | Installs apps on the Apple TV |
| **Actual Budget** | Self-hosted budgeting |
| **actual-flow** | Twice-daily import of bank transactions from Lunch Flow into Actual |
| **trading212** | Weekly sync of the Trading 212 balance into Actual |

</details>
