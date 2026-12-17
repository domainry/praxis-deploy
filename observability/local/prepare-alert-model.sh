#!/bin/sh
# Optional, local-only Qwen route. Run in the deployment repository.
set -eu
dir=.local/observability/models
mkdir -p "$dir"
sha=6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e
if ! test -f "$dir/alarm.gguf"; then
  curl --fail --location --retry 2 --output "$dir/alarm.part" \
    'https://modelscope.cn/models/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/master/qwen2.5-1.5b-instruct-q4_k_m.gguf'
  printf '%s  %s\n' "$sha" "$dir/alarm.part" | shasum -a 256 -c -
  mv "$dir/alarm.part" "$dir/alarm.gguf"
fi
printf '%s  %s\n' "$sha" "$dir/alarm.gguf" | shasum -a 256 -c -
docker build -t praxis-alert-model:local - <observability/local/AlertModel.Containerfile
