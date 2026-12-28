---
type: how-to
tags: [hermes, nouride, opencode, vercel-ai-gateway, deepseek, model-config, home, nixos, fedora]
created: 2026-12-28
last_verified: 2026-12-28
status: current
---

# Point Hermes, Nouride, and OpenCode at DeepSeek V4.1 Flash via Vercel AI Gateway

Request: "ssh to moo@home help me change the hermes agent model and nouride model to
deepseek flash from vercel ai gateway ... also do it for opencode on moo@fedora".

All three agents were moved from their previous provider (OpenCode Go, or the local
OpenCode Go proxy) to Vercel AI Gateway's OpenAI-compatible endpoint,
`https://ai-gateway.vercel.sh/v1`, with model id `deepseek/deepseek-v4.1-flash` and a
Vercel AI Gateway API key (`vck_...`, stored only in the places noted below).

## Time estimate

About 5 min of wall clock for the change itself, plus reading the docs. Measured markers
from the session: first backup at `09:03:40 WIB`, Midway provider add at `09:05:13 WIB`,
Nouride restart at `09:05:47 WIB`, OpenCode edit at `09:06 WIB`.

- Hermes config edit + one-shot test: a few seconds each.
- Hermes gateway reload (drain + systemd respawn): old process exited at `09:04:55`, new
  gateway banner at `09:05:06` (about 30 s from `systemctl reload` at `09:04:41`).
- Nouride `provider add` probe: instant; `systemctl restart nouride.service` returned
  immediately and the daemon was up with the new provider within seconds.
- OpenCode: `opencode models` and a one-shot `opencode run` returned within seconds.

No rebuilds, package installs, or long-running steps were involved.

## 1. Verify the gateway and model id

Vercel AI Gateway exposes the OpenAI Chat Completions API at
`https://ai-gateway.vercel.sh/v1` with `Authorization: Bearer <AI_GATEWAY_API_KEY>`.
Check the key and confirm the exact model id from Fedora:

```bash
export KEY='<VERCEL_AI_GATEWAY_KEY>'
curl -sS https://ai-gateway.vercel.sh/v1/models \
  -H "Authorization: Bearer $KEY" \
  -o /tmp/opencode/vercel_models.json -w "%{http_code}\n"
python3 -c "
import json
d=json.load(open('/tmp/opencode/vercel_models.json'))
print([m['id'] for m in d['data'] if 'deepseek' in m['id'].lower()])
"
```

Result: HTTP 200; the list contains `deepseek/deepseek-v4.1-flash` (context 1048576,
max output 32768). A tiny chat completion confirmed the key is usable for inference:

```bash
curl -sS https://ai-gateway.vercel.sh/v1/chat/completions \
  -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"model":"deepseek/deepseek-v4.1-flash","messages":[{"role":"user","content":"Reply with exactly: ok"}],"max_tokens":20}'
```

The response content was `ok`, and its gateway metadata resolved the request to provider
`token-pass` (the account/routing behind this API key), with fallbacks available.

The model id is the namespaced gateway form `deepseek/deepseek-v4.1-flash`, not the bare
`deepseek-flash` that Hermes used for its direct-DeepSeek auxiliary models.

## 2. Hermes Agent on `home`

Hermes runs on `home` as root: source `/opt/hermes-source`, venv `/opt/hermes-venv`,
state `/root/.hermes`, managed by `hermes-gateway.service`. `moo` has passwordless sudo.

Hermes ships a built-in `ai-gateway` provider profile. In
`/opt/hermes-source/plugins/model-providers/ai-gateway/__init__.py` it sets
`base_url="https://ai-gateway.vercel.sh/v1"` and `env_vars=("AI_GATEWAY_API_KEY",)`.
So the steps are: put the key in `/root/.hermes/.env`, set the provider and model.

Back up first:

```bash
ssh moo@home '
TS=$(date +%Y%m%d-%H%M%S)
sudo cp -p /root/.hermes/config.yaml /root/.hermes/config.yaml.bak-pre-vercel-$TS
sudo cp -p /root/.hermes/.env /root/.hermes/.env.bak-pre-vercel-$TS
'
```

Append/replace `AI_GATEWAY_API_KEY` in `/root/.hermes/.env` (chmod 600 stays as-is) and
set the config keys. `hermes config set` is the supported way and updates the YAML in
place:

```bash
ssh moo@home '
KEY="<VERCEL_AI_GATEWAY_KEY>"
if sudo grep -q "^AI_GATEWAY_API_KEY=" /root/.hermes/.env; then
  sudo sed -i "s|^AI_GATEWAY_API_KEY=.*|AI_GATEWAY_API_KEY=$KEY|" /root/.hermes/.env
else
  printf "AI_GATEWAY_API_KEY=%s\n" "$KEY" | sudo tee -a /root/.hermes/.env >/dev/null
fi
sudo chmod 600 /root/.hermes/.env
sudo /opt/hermes-venv/bin/hermes config set model.provider ai-gateway
sudo /opt/hermes-venv/bin/hermes config set model.default deepseek/deepseek-v4.1-flash
sudo /opt/hermes-venv/bin/hermes config set model.base_url https://ai-gateway.vercel.sh/v1
'
```

Output when switching provider included a useful notice: setting `model.provider` to
`ai-gateway` cleared the old `model.base_url` and `model.api_mode` (they belonged to the
previous `opencode-go` route). The next command set the Vercel base URL explicitly.

Resulting config head:

```yaml
model:
  context_length: 1000000
  default: deepseek/deepseek-v4.1-flash
  provider: ai-gateway
  base_url: https://ai-gateway.vercel.sh/v1
```

Verify with the resolver and a real one-shot call (it returned `ok`):

```bash
ssh moo@home '
sudo /opt/hermes-venv/bin/hermes config get model.provider
sudo /opt/hermes-venv/bin/hermes config get model.default
sudo /opt/hermes-venv/bin/hermes config get model.base_url
sudo /opt/hermes-venv/bin/hermes chat -Q -q "Reply with exactly: ok"
'
```

The CLI prints `the dependency environment is built for Python 3.14, but this process runs
Python 3.13`; that is cosmetic and pre-existing on this box.

Reload the gateway (its systemd `ExecReload` sends `SIGUSR1`, a drain-aware restart
request, rather than a config in-place reload):

```bash
ssh moo@home 'sudo systemctl reload hermes-gateway.service; sleep 8; systemctl show hermes-gateway.service -p MainPID -p ActiveEnterTimestamp -p NRestarts; systemctl is-active hermes-gateway.service'
```

Observed: the old supervisor drained and exited `75/TEMPFAIL` at `09:04:55`; systemd
respawned it; the gateway banner appeared at `09:05:06`, and the unit was `active` with a
new MainPID (`902528`, restarts=1). During that stop the unit's `ExecStopPost`
(`python -m gateway.cgroup_cleanup`) logged
`ModuleNotFoundError: No module named 'hermes_sdk'` and exited 1; systemd still restarted
the service because the main process exit status 75 is in `RestartForceExitStatus`. That
cleanup trace is harmless noise for the restart, not a gateway startup failure.

Not changed: Hermes `auxiliary.*` tasks and `fallback_providers` still point at the
direct DeepSeek API (`https://api.deepseek.com/v1`, provider `deepseek`, model
`deepseek-flash`). Only the main agent model (and therefore delegation, which inherits
the empty `delegation.model`) moved to Vercel AI Gateway.

## 3. Nouride on `home`

Layout: install at `/srv/nouride`, runtime config at `/srv/nouride/.nouride/config.toml`
(owner `nouride:nouride`, mode 600), systemd unit `nouride.service`. Note the installed
unit runs the daemon as `root` (`systemctl show nouride.service -p User` -> `User=root`),
even though `~/code/projects/home-nixos/hosts/home/nouride.nix` specifies
`User=nouride`; the files in the state dir are owned by `nouride`.

Nouride's provider model: a `[providers.<name>]` profile is an endpoint (`kind`,
`base_url`, and `api_key` = a secret **name**, never the value). Agent packs name a
provider and model; `[llm.defaults]` applies to agents that override nothing. Secrets
live encrypted in `data/secrets.enc` (key in `/etc/nouride/nouride.env`).

Back up and add the profile with the CLI (key via stdin so it never appears in argv or
shell history; the CLI probes the endpoint before writing):

```bash
printf '%s' '<VERCEL_AI_GATEWAY_KEY>' | ssh moo@home '
sudo -u nouride /srv/nouride/nouride provider add vercel --kind openai \
  --url https://ai-gateway.vercel.sh/v1 --stdin
'
```

Output: `probe ok: 574 model(s) offered` / `✓ profile vercel: applied`. It appended to
`config.toml`:

```toml
[providers.vercel]
kind = "openai"
base_url = "https://ai-gateway.vercel.sh/v1"
api_key = "vercel_api_key"
```

and stored the secret as `vercel_api_key` in the encrypted store.

Point the defaults at it. Edit `[llm.defaults]` so it reads:

```toml
[llm.defaults]
provider = "vercel"
model = "deepseek/deepseek-v4.1-flash"
```

The commands used:

```bash
ssh moo@home '
sudo cp -p /srv/nouride/.nouride/config.toml /srv/nouride/.nouride/config.toml.bak-pre-vercel-$(date +%Y%m%d-%H%M%S)
sudo sed -i "s|^provider = \"opencode\"$|provider = \"vercel\"|; s|^model = \"deepseek-v4.1-flash\"$|model = \"deepseek/deepseek-v4.1-flash\"|" /srv/nouride/.nouride/config.toml
sudo chown nouride:nouride /srv/nouride/.nouride/config.toml
sudo chmod 600 /srv/nouride/.nouride/config.toml
sudo /srv/nouride/nouride config check
sudo systemctl restart nouride.service
sudo /srv/nouride/nouride agents
'
```

`config check` passed (only the pre-existing warning about `[llm.limits]` having no
daily cap). `nouride agents` then showed:

```text
● nourider Nourider
    idle · vercel/deepseek/deepseek-v4.1-flash
```

`nouride doctor` also listed `providers with credentials: opencode, vercel` and
`agents running: nourider`. The daemon reads `[llm.defaults]` at boot; `config explain
llm.defaults.provider` states a saved change waits for a restart, hence the systemd
restart.

## 4. OpenCode on Fedora

OpenCode v2 config lives in `~/.config/opencode/opencode.json`. Custom providers use
the `providers` object: map key = provider id, `package` selects the runtime, and
`models` keys are OpenCode model ids sent upstream via `modelID`. The API key lives in a
0600 secret file and is referenced with the `{file:...}` template (same pattern as the
existing `orvix` provider).

Backup, write the key file (no trailing newline, matching `orvix-api-key`), and add the
provider:

```bash
cp -p ~/.config/opencode/opencode.json ~/.config/opencode/opencode.json.bak-pre-vercel-$(date +%Y%m%d-%H%M%S)
printf '%s' '<VERCEL_AI_GATEWAY_KEY>' > ~/.config/opencode/secrets/vercel-api-key
chmod 600 ~/.config/opencode/secrets/vercel-api-key
```

Add under `providers`:

```json
"vercel": {
  "name": "Vercel AI Gateway",
  "package": "@opencode/ai/providers/openai-compatible",
  "settings": {
    "baseURL": "https://ai-gateway.vercel.sh/v1",
    "apiKey": "{file:~/.config/opencode/secrets/vercel-api-key}"
  },
  "models": {
    "deepseek-v4.1-flash": {
      "modelID": "deepseek/deepseek-v4.1-flash",
      "name": "DeepSeek V4.1 Flash",
      "limit": {
        "context": 1048576,
        "output": 32768
      },
      "capabilities": {
        "tools": true
      }
    }
  }
}
```

and set the top-level default:

```json
"model": "vercel/deepseek-v4.1-flash"
```

The map key (`deepseek-v4.1-flash`) is the OpenCode-side model id; `modelID` is what
gets sent to Vercel (`deepseek/deepseek-v4.1-flash`). OpenCode reloads config live (no
service restart needed). Verify:

```bash
opencode models | grep -i "vercel/deepseek"
opencode run -m vercel/deepseek-v4.1-flash --format default "Reply with exactly: ok"
```

The model list includes `vercel/deepseek-v4.1-flash` (alongside discovered
`vercel/deepseek/...` catalog entries that share the same provider id), and the run
printed `ok`. Other settings (compaction, plugins, MCP, instructions, the `orvix` and
`local` providers) were left untouched; the only diff is the new top-level `model` value
and the new `providers.vercel` block.

## Gotchas

- **Do not put the key in a command-line argument** for Nouride; `nouride provider add`
  reads it from stdin and stores it in the encrypted secret store. For Hermes and
  OpenCode it is written to a 0600 file (`.env` or `secrets/`).
- **`sudo sed -i` changes ownership** of the edited file to `root:root`. After editing
  `/srv/nouride/.nouride/config.toml` that way, `sudo -u nouride nouride config check`
  failed with `Cannot read ... permission denied`; fix with
  `sudo chown nouride:nouride ... && sudo chmod 600 ...` (the daemon itself runs as root
  and reads it either way).
- **Hermes provider switch clears stale route fields.** `model.provider=ai-gateway`
  removed the old `model.base_url` (`https://opencode.ai/zen/go/v1`) and `model.api_mode`;
  set the Vercel base URL explicitly afterwards if you want it in `config.yaml` (the
  built-in provider already knows it).
- **Hermes reload is a drain-aware restart** (`ExecReload` = `kill -USR1 $MAINPID`), not a
  hot config reload. Expect a brief restart of `hermes-gateway.service`. The
  `cgroup_cleanup` `hermes_sdk` trace during stop is noise; check `systemctl is-active`
  and the startup banner instead.
- **Vercel model ids are namespaced.** Use `deepseek/deepseek-v4.1-flash` on the
  gateway, not `deepseek-flash`.
- **Nouride config changes need a restart** for `[llm.defaults]`; adding a provider
  profile with `nouride provider add` was picked up live. `nouride agents` shows the
  effective `provider/model` per agent.

## Not verified

- No Telegram/Discord/WhatsApp message was sent to Hermes or Nouride to test a full chat
  turn after the restart; Hermes was tested with a CLI one-shot and Nouride via
  `nouride agents` / `nouride doctor` plus its startup probe.
- Hermes auxiliary models (`compression`, `vision`, titles, memory passes, etc.) and
  `fallback_providers` remain on the direct DeepSeek endpoint; they were not exercised.
- OpenCode was tested only with a short non-streaming prompt; long agentic turns,
  tool calls and automatic compaction at the 1M context limit were not exercised.
- The Vercel AI Gateway key's billing/spend limits were not checked.

## References

- [Vercel AI Gateway docs](https://vercel.com/docs/ai-gateway)
- [OpenAI Chat Completions API with AI Gateway](https://vercel.com/docs/ai-gateway/sdks-and-apis/openai-chat-completions) - base URL, Bearer auth, `/v1/models` and `/v1/chat/completions`
- [Hermes Agent - LLM and Model Providers](https://hermes-agent.nousresearch.com/docs/integrations/providers) - built-in `ai-gateway` provider, `AI_GATEWAY_API_KEY`, `hermes config set`, auxiliary/fallback notes
- [Nouride - Provider profiles](https://nouride.com/en/docs/providers/configuration/) - `[providers.*]` profile shape, `api_key` is a secret name, `nouride provider add ... --stdin`, `[llm.defaults]`, restart behavior
- [OpenCode - Providers](https://opencode.ai/docs/providers) - custom `providers` block, `settings.baseURL`, `models` + `modelID`, OpenAI-compatible package
- [OpenCode - Configuration](https://opencode.ai/docs/config)
- Local source on `home`: `/opt/hermes-source/plugins/model-providers/ai-gateway/__init__.py` (base URL and env var), `/srv/nouride/config.example.toml` (`[providers.*]` and `[llm.defaults]` documentation)

## Related

- [[opencode-hermes-default-model-opencode-go-2026-11-27]]
- [[opencode-orvix-provider-from-hermes-agent-2026-11-22]]
- [[hermes-agent-update-v1-1-1-cua-driver-nixld-2026-12-25]]
- [[hermes-gateway-restart-2026-12-18]]
