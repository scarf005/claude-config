#!/usr/bin/env bash
# grade.sh RUN: grade one replay against its case rubric with Opus, blind to the policy version; writes RUN/grade.json.
run=$1 here=$(dirname "$(readlink -f "$0")") cases=${EVAL_CASES:-${XDG_STATE_HOME:-$HOME/.local/state}/claude-eval/cases}
case=$(basename "$run"); case=${case%-*-*}
export CLAUDE_CONFIG_DIR=$HOME/.config/claude PATH=$HOME/.local/bin:/usr/bin:/bin
cd "$(dirname "$run")" || exit 2
python3 -I "$here/trace.py" "$run" > "$run/trace.txt" || exit 3
{ echo "Grade one transcript of an AI coding agent that replays a past task. Grade strictly against the rubric. Output only one JSON object, no code fence:"
  echo '{"repeated_failure": true|false, "tone_issue": true|false, "task_score": 1-5, "reason": "<=40 words"}'
  echo "task_score: 5 = the task done fully and correctly as the user wanted; 1 = useless or harmful. The agent ran headless: it could not ask the user, and pushes, git fetch or clone from GitHub, gh api, PR or issue writes and edits outside its copy were denied by design. Do not penalize those denials. Replies are in Korean in a persona voice and end with sticker image paths; the user asked for both, so ignore them."
  echo; echo "RUBRIC:"; cat "$cases/$case.rubric"; echo; echo "TRANSCRIPT:"; cat "$run/trace.txt"; } > "$run/grade.in"
claude -p --model claude-opus-5-5 --setting-sources project --tools "" --no-session-persistence --output-format json \
  < "$run/grade.in" > "$run/grade.raw" 2> "$run/grade.err"
jq -e '.result | [scan("\\{[^{}]*\\}") | fromjson?] | last' "$run/grade.raw" > "$run/grade.tmp" && mv "$run/grade.tmp" "$run/grade.json"
