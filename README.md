<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:0f2027,50:203a43,100:2c5364&height=170&section=header&text=Mini-Muse&fontSize=52&fontColor=ffffff&animation=fadeIn&fontAlignY=38&desc=A%20self-hosted%20personal%20agent%20with%20an%20approval%20gate&descAlignY=60&descSize=15" width="100%" alt="Mini-Muse"/>

[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?style=for-the-badge&logo=docker&logoColor=white)](https://www.docker.com/)
[![Self-hosted](https://img.shields.io/badge/Self--hosted-127.0.0.1%20only-0f2027?style=for-the-badge&logo=homeassistant&logoColor=white)](#run-on-windows-11)
[![Approval gate](https://img.shields.io/badge/Sentinel-approval%20gate-2c5364?style=for-the-badge&logo=shield&logoColor=white)](#permissions)

</div>

A self-hosted personal agent with a Sentinel approval gate. This copy is personalized as **Dia** for Nagendra, with a small safe starter memory. It is separate from the local Phase 6 voice/PWA agent.

The idea in one line: the agent can read and think on its own, but anything that leaves the machine or changes files waits for your approval, with the exact arguments shown.

## ▶️ Run on Windows 11

Start Docker Desktop first. Then, from this folder in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

On first run, the script creates `.env` with random local tokens and opens it in Notepad. Set `LLM_PROVIDER`, the matching API key, and a model that is available on that provider account. Save, close Notepad, and press Enter. The script validates the config, builds the containers, waits for the UI, prints the sign-in token and opens `http://127.0.0.1:8080`.

Stop it without deleting data:

```powershell
powershell -ExecutionPolicy Bypass -File .\stop.ps1
```

<details>
<summary><b>🩺 If startup fails</b></summary>

<br/>

Capture the status and logs (never paste `.env` or API keys into chat):

```powershell
docker compose ps
docker compose logs --tail=200
```

</details>

## 🧩 How it fits together

```mermaid
flowchart LR
    U[You, on 127.0.0.1] --> F[frontend<br/>React + nginx<br/>no secrets, no internet route]
    F --> B[backend / Sentinel<br/>LLM calls, approvals, brain]
    B --> S[sandbox<br/>shell, Python, files, Chromium<br/>no API keys]
    S --> E[egress proxy<br/>public IPs, ports 80/443 only]
    E --> I[(Internet)]
```

| Service | Holds secrets | Networks | Job |
|---|---|---|---|
| frontend | no | web (internal) | React UI behind nginx, bound to 127.0.0.1 |
| backend | yes | web, sandbox_net, outbound | Sentinel: LLM calls, approvals, heartbeat, brain |
| sandbox | no API keys | sandbox_net (internal) | Shell, Python, files, headless Chromium |
| egress | no | sandbox_net, outbound | Proxy that only reaches public IPs on 80/443 |

The backend runs as a non-root user with a read-only container filesystem. The frontend has no direct internet route. The sandbox has no host filesystem, host network or provider API keys; its only internet path is the egress proxy, which refuses private/host addresses and non-web ports.

## 🔐 Permissions

**Automatic:**

- `read_file`, `list_workspace`, `read_memory`
- `browse_read` only for domains in `BROWSE_ALLOWED_DOMAINS` (including subdomains)

**Needs approval, with the exact arguments shown:**

- `web_search` (the exact query leaves the machine)
- `browse_read` for every non-allowlisted domain
- `run_shell`, `write_file`, `delete_file`, `http_post`
- `update_tasks` (also accepted as `manage_tasks`) and `update_memory`

Denied or timed-out actions are not executed and the model is told not to retry them.

<details>
<summary><b>💓 Heartbeat tasks</b></summary>

<br/>

Open tasks live in `brain/TASKS.md`. The heartbeat records when each task was last attempted, so a task is not rechecked before its schedule is due.

```markdown
- [ ] (abc123) Check this on every heartbeat.
- [ ] (def456) [once] Check this only once.
- [ ] (ghi789) [daily] Check this once every 24 hours.
- [ ] (jkl012) [every:6h] Check this every six hours.
```

Chat and heartbeat agent runs are serialized, so they cannot race on the workspace or brain. Set `HEARTBEAT_INTERVAL_MINUTES=0` to disable scheduled heartbeats.

</details>

<details>
<summary><b>⚠️ Safety limits — read before approving anything</b></summary>

<br/>

- Read a command before approving it. An approved command has the whole sandbox, including `/workspace`.
- Shell cleanup kills processes left behind by a command, including `setsid` daemons, but containers still share a kernel. This is not a virtual-machine boundary.
- The sandbox can attempt connections to the backend on their private Docker network. It does not know the UI token, and the backend rate-limits requests and failed sign-ins.
- `web_search` parses DuckDuckGo's HTML page, which can rate limit or change.
- Tool arguments and outputs are truncated in the persisted activity log. The live approval card still shows the exact payload that would run.
- Keep the UI on `127.0.0.1`. For a VPS, use an SSH tunnel or a TLS reverse proxy; never expose it over plain HTTP.

</details>

<details>
<summary><b>☁️ Moving to a Linux VPS</b></summary>

<br/>

1. Copy the folder, then `cp .env.example .env`.
2. Set the provider key/model and both tokens (`openssl rand -hex 24` for each token).
3. Run `docker compose up --build -d`.
4. Reach it with `ssh -L 8080:localhost:8080 user@server`, or put a TLS reverse proxy in front.
5. An internal Docker network can still reach services listening on the host's bridge address. Firewall them, or on Docker Engine 28+ add `driver_opts: { com.docker.network.bridge.gateway_mode_ipv4: isolated }` to `sandbox_net`.

</details>

<details>
<summary><b>🗂️ Data</b></summary>

<br/>

`brain/` is a normal folder and is the source of truth for identity, soul, memory and tasks. `brain/MEMORY.md` is gitignored so personal memory is not pushed by accident; `start.ps1` creates it from `brain/MEMORY.example.md` when it is missing.

Chat history, activity, heartbeat state and screenshots are in the `sentinel_data` volume. The agent's files are in the `workspace` volume. `docker compose down` keeps both volumes; `docker compose down -v` deletes them.

</details>
