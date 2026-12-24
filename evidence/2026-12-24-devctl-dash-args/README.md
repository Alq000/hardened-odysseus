# BACKLOG 1.6: `devctl gpu-exec ls -la` failed ("jq: Unknown option -la")

- **Cause:** files/cc_devctl builds the JSON with `jq ... --args "$@"`. jq still parses options after `--args`, so any
  command argument starting with `-` was taken as a jq option. I had been working around it with wrapper scripts.
- **Fix:** `--args -- "$@"` at both call sites (gpu-exec, gpu-bg). The first `--` ends jq's options; anything after
  it, including a literal `--`, stays an argument.
- **Tested:** jq_before_after.txt (jq 1.7, the same major version as Arch). `bash -n` passes.
- **Live after promote only:** devctl in this sandbox is installed from this file on titan.
