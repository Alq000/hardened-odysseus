# Odysseus status export (version 1)

`odysseus_status.py` runs next to Odysseus (the launcher starts it). It publishes one JSON document:

- **File:** `$XDG_RUNTIME_DIR/odysseus/status.json`. It is rewritten atomically, and only when a value changes,
  so polling it with `jq` is cheap and you never read a half-written file.
- **Stream:** `$XDG_RUNTIME_DIR/odysseus/status.sock` (unix socket). Connect to it and you get the whole document
  as one line right away, then a new line on every change. During 30 s of silence it sends an empty keep-alive
  line. It never reads anything you send.
  Example: `socat -u UNIX-CONNECT:$XDG_RUNTIME_DIR/odysseus/status.sock -`
- **Access:** the directory is mode 0700 and the socket 0600, so only your user can read them.

Values are rounded (tok/s to 1, power to 5 W, VRAM to 64 MiB, clocks to 15 MHz…) so that sensor noise does not
cause rewrites. A field is `null` when its source does not report it.

**Poll intervals:**

| Source | Interval |
|---|---|
| model | 1 s while busy or starting, 3 s when idle |
| GPUs | 2 s |
| Odysseus health, RAM | 5 s |
| everything else (files and local sockets) | 0.5 s |

## Top level
| field | type | meaning |
|---|---|---|
| `version` | int | schema version (1) |
| `updated` | string | local time of this write, ISO 8601 |
| `daemon_started` | string | when the daemon started |
| `summary` | string | one line for status bars, e.g. `glm53 busy 41 tok/s \| chat tool (web_search) \| browser br_click \| 1 approval` |
| `model` `maya` `h3img` `browser` `gate` `odysseus` `gpus` `memory` | | sections below |

## `model` — the local-model slot (glm53 or qwen4)
| field | meaning |
|---|---|
| `state` | `stopped` (no server), `starting` (socket there, server loading or compiling), `parked` (stopped after idle by the model switch; the next chat request starts it again), `ready` (idle), `busy` (generating), `queued` (requests waiting, none running) |
| `slot` | `glm53` or `qwen4`, from the served model name |
| `name` | served model id |
| `max_model_len` | context length the server was started with |
| `vision` | `true` or `false` if the launcher records it, else `null` |
| `requests_running` / `requests_waiting` | from vLLM's `/metrics` |
| `gen_tok_s` / `prompt_tok_s` | generation and prefill throughput over the last poll interval |
| `kv_cache_pct` | KV cache used, % |
| `prefix_cache_hit_pct` | prefix-cache hit rate since the server started, % |
| `preemptions_total` / `generated_tokens_total` | counters since the server started |

To tell **thinking from writing**, use `odysseus.chats[].state` below: vLLM itself does not know the difference.

## `odysseus`
| field | meaning |
|---|---|
| `state` | `down` (HTTP not answering), `ready`, `busy` (at least one chat active), `unknown` (not yet checked) |
| `active_chats` | number of chats not in `done`, `error` or `stopped` |
| `chats[]` | per chat (up to 20): `id`, `state`, `tool`, `model`, `since`, `round`, `tokens_out`, `tok_s`, `approval`, and `title` only when `STATUS_TITLES=1` |
| `background_jobs[]` | as Odysseus reports them |
| `reported` | when Odysseus last wrote its report |

**Chat states:**

| state | meaning |
|---|---|
| `prep` | building context |
| `thinking` | reasoning tokens streaming |
| `writing` | answer tokens streaming |
| `tool` | a tool is running; its name is in `tool` |
| `approval` | waiting for you at the gate |
| `done` | finished |
| `error` | failed |
| `stopped` | stopped by you |

The chat states come from Odysseus itself (titan patch 32). Without that patch, `chats` is empty and `state` only
says whether Odysseus answers.

## `browser` — the agent's browser
| field | meaning |
|---|---|
| `state` | `stopped`, `starting`, `idle` or `busy` (a `br_*` tool is running) |
| `tool` / `since` | the running tool and its start time (unix seconds) |
| `last_tool` / `last_at` | the previous tool and when it finished |
| `url` / `tabs` | the page shown and the number of tabs |

## `h3img` — the image and video pipeline
| field | meaning |
|---|---|
| `state` | `stopped`, `starting` or `running` (the server socket answers) |
| `queued_jobs` | job files waiting in the queue |
| `job` | the current or last job, or `null`; see the next table |

**Fields of `job`:**

| field | meaning |
|---|---|
| `job` | job id |
| `kind` | `picture` or `video` |
| `text` | the pipeline's own status line (the same as STATUS.txt) |
| `step` | the current stage |
| `item` / `of` | e.g. render 2 of 4 |
| `percent` | rough: items started out of total |
| `started` / `updated` | local time, ISO 8601 |

`job.text` ends in `done`, `failed` or `delivered` when the job is over.

## `gate` — titan's approval gate
| field | meaning |
|---|---|
| `state` | `stopped`, `running` or `error` |
| `pending` | number of actions waiting for your approval |
| `items[]` | up to 10: `tool`, `summary` (what it wants to do), `since` |

## `maya`
`state`: `stopped`, `starting` or `running`.

## `gpus[]` — through NVML; empty if the driver library is missing
Each entry has these fields:

- `index`
- `temp_c`
- `power_w` and `power_limit_w`
- `util_pct`
- `mem_used_mib` and `mem_total_mib`
- `sm_mhz`
- `throttle`: a list drawn from `power_cap`, `hw_slowdown`, `sw_thermal`, `hw_thermal` and `power_brake`

## `memory`
`ram_available_gib`, `ram_total_gib`, `page_cache_gib` (page cache matters for how fast models load).

## Examples
```sh
jq -r .summary   "$XDG_RUNTIME_DIR/odysseus/status.json"
jq -r '.model | "\(.slot // "-") \(.state) \(.gen_tok_s // 0) tok/s"' "$XDG_RUNTIME_DIR/odysseus/status.json"
jq -r '.gpus | map("\(.temp_c)C \(.power_w)W") | join(" ")' "$XDG_RUNTIME_DIR/odysseus/status.json"
```
See `odysseus-status-polybar` for a polybar module that follows the stream, with no polling.
