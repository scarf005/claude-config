#!/usr/bin/env bash
# run.sh OUT CASE VARIANT SAMPLE: replay one case headless under one policy version; writes OUT/runs/CASE-VARIANT-SAMPLE.
set -u
out=$1 case=$2 variant=$3 sample=$4
cases=${EVAL_CASES:-${XDG_STATE_HOME:-$HOME/.local/state}/claude-eval/cases}
run="$out/runs/$case-$variant-$sample"
# A folder without rc is a run that died; hide it from summary.py and start clean.
[ -d "$run" ] && mv "$run" "$out/runs/.stale-$(date +%s)-${run##*/}"
mkdir -p "$run"
cp -a --reflink=auto "$out/templates/$case" "$run/work"
export CLAUDE_CONFIG_DIR=$HOME/.config/claude GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0
export PATH=$HOME/.local/bin:$HOME/.local/share/bin:$HOME/.local/share/cargo/bin:$HOME/.local/share/coursier/bin:$HOME/.local/share/deno/bin:$HOME/.local/share/mise/shims:/usr/local/bin:/usr/bin:/bin
cd "$run/work" || exit 2
timeout -k 30 1500 claude -p "$(cat "$cases/$case.prompt")" --model "${EVAL_MODEL:-claude-opus-5-5}" --setting-sources project \
  --settings "$out/settings.json" --append-system-prompt-file "$out/policies/$variant.md" --add-dir "$out/userdir" \
  --no-session-persistence --output-format stream-json --verbose > "$run/out.jsonl" 2> "$run/err.log"
echo $? > "$run/rc"
