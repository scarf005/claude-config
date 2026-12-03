#!/usr/bin/env bash
# drive.sh NAME REV...: replay every case in cases/map.txt under the global AGENTS.md of each git revision, grade each
# run blind, and print the summary. Rerunning the same NAME skips finished runs.
set -u
here=$(dirname "$(readlink -f "$0")") name=$1; shift
cases=${EVAL_CASES:-${XDG_STATE_HOME:-$HOME/.local/state}/claude-eval/cases}
out=${XDG_STATE_HOME:-$HOME/.local/state}/claude-eval/$name
mkdir -p "$out/policies" "$out/templates" "$out/userdir/.claude" "$out/runs"
ln -sfn "$HOME/.config/claude/skills" "$out/userdir/.claude/skills"
ln -sfn "$HOME/.config/claude/agents" "$out/userdir/.claude/agents"
jq --arg R "$out" -f "$here/settings.jq" "$HOME/.config/claude/settings.json" > "$out/settings.json"
persona=$HOME/.config/persona/active.md
variants=()
for rev in "$@"; do
  v=$(git -C "$HOME/.config" rev-parse --short "$rev") || exit 2
  variants+=("$v")
  { git -C "$HOME/.config" show "$rev:AGENTS.md" | sed "s|@$persona|the persona below|"
    printf '\n# Persona\n\n'; cat "$persona"; } > "$out/policies/$v.md"
done
# map.txt: CASE REPO COMMIT [PATH...]; a snapshot is `git archive` of those paths, committed once. Each run edits its own copy.
while read -r case repo commit paths; do
  t="$out/templates/$case"
  git -C "$t" rev-parse -q --verify HEAD > /dev/null 2>&1 && continue
  mkdir -p "$t" && git -C "$repo" archive "$commit" -- $paths | tar -x -C "$t" && git -C "$t" init -q
  git -C "$repo" remote -v | awk '$3=="(fetch)"{print $1, $2}' | while read -r r u; do git -C "$t" remote add "$r" "$u" && git -C "$t" remote set-url --push "$r" no_push; done
  git -C "$t" add -A && git -C "$t" -c user.name=eval -c user.email=eval@localhost commit -qm "snapshot $commit"
done < "$cases/map.txt"
jobs=()
for s in $(seq "${EVAL_SAMPLES:-3}"); do
  while read -r case _; do for v in "${variants[@]}"; do jobs+=("$case $v $s"); done; done < "$cases/map.txt"
done
lane() {
  for ((i = $1; i < ${#jobs[@]}; i += 3)); do
    set -- ${jobs[$i]}
    run="$out/runs/$1-$2-$3"
    [ -f "$run/rc" ] || "$here/run.sh" "$out" "$@"
    [ "$(cat "$run/rc")" = 0 ] && [ ! -s "$run/grade.json" ] && timeout -k 30 600 "$here/grade.sh" "$run"
  done
}
lane 0 & lane 1 & lane 2 & wait
python3 -I "$here/summary.py" "$out"
