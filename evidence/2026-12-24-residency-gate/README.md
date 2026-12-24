# Residency, part 1: llm_gate.py (dev endpoints reachable only by the launcher; auto-sleep / wake-on-request)

The residency task needs vLLM's sleep/wake endpoints, and those only exist with `VLLM_SERVER_DEV_MODE=1`. Today
Odysseus, cc-llm and the agent all reach the model through one plain socat socket (glm53.sock -> :8000), so turning
dev mode on would hand `/sleep`, `/wake_up` and `/collective_rpc` to all of them.

`files/llm_gate.py` (new, stdlib only) replaces that socat. It runs inside the model's pod.

**Public socket (glm53.sock)** passes only inference paths:
- GET: /v1/models, /health, /metrics, /version, /ping
- POST: /v1/chat/completions, /v1/completions, /v1/responses, /v1/embeddings, /tokenize, /detokenize

Everything else gets 403 and is never sent to vLLM.

Exactly **one** request goes upstream per connection:
- a single Content-Length is required and chunked bodies are refused;
- the body is forwarded byte-exact and the client is not read again, so a pipelined second request cannot be
  smuggled in;
- `Connection: close` is forced.

**Control socket** goes only to the launcher. It is never mounted into Odysseus, the agent or the sandbox. Paths:
- GET /state
- POST /sleep
- POST /wake
- POST /idle?minutes=N

**Auto-sleep** after N idle minutes (0 = off), and never while a request or stream is open. A request that arrives
while the model is asleep triggers a wake first: `/wake_up`, plus `reload_weights` for level 2. The request is then
forwarded, so the caller only sees a slower first token. /metrics and /health never wake it.

## Tested here: 23 tests pass against a fake vLLM (llm_gate_tests.txt)
| Check | Result |
|---|---|
| Dev and unknown endpoints: /sleep, /wake_up, /is_sleeping, /collective_rpc, /reset_prefix_cache, /start_profile, /server_info | 403, and the fake vLLM saw **nothing** |
| Evasion variants: `/v1/../sleep`, `/%73leep`, `//sleep`, an absolute URL, backslashes, a wrong method, a lowercase method | 403, nothing forwarded |
| Smuggling: chat request + pipelined `POST /sleep?level=2` on one connection | only the chat request reached vLLM, body byte-exact |
| Chunked body, or two Content-Length headers | 400 |
| Expect: 100-continue | the gate answers 100 itself and does not forward the header |
| Control socket sleep, then a chat request | vLLM got /sleep?level=1, then /wake_up, then the chat; /state counts 1 sleep and 1 wake |
| Level 2 | the wake calls /collective_rpc `{"method":"reload_weights"}` before forwarding |
| Auto-sleep at 0.6 s idle with a 2.5 s stream open | no sleep during the stream; sleep after it ended |
| Socket permissions; public socket asked for /state | both 0600; /state on the public socket gets 403 |

## Not done yet (needs the GPUs alone, after the glm53 baseline)
- **Real measurements** on vLLM 0.1.dev20073 with the real settings:
  - sleep L1/L2 + wake + reload_weights;
  - VRAM left while asleep;
  - wake time with 0/20/50% of the files evicted;
  - comparison with a cold restart;
  - the RAM ceiling.
  Open risks: glm53's pinned 110 GiB of CPU-offloaded experts, and EXL3 with reload_weights.
- **Launcher integration** (glm53/qwen4), after the measurements:
  - run llm_gate in a container from the model image inside the pod, in place of the socat container;
  - `VLLM_SERVER_DEV_MODE=1` only once the gate is in place;
  - the idle setting.
  All of it titan-only, through cc promote.
- **The proof on titan:** a curl through Odysseus's bridge (:8091) to /sleep must get 403, and through the control
  socket it must work.
