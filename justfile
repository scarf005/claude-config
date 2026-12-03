# scan every commit and the tracked files for secrets
audit:
    go run github.com/zricethezav/gitleaks/v8@v8.30.0 git --redact --no-banner .

# run gitleaks on every commit
install-hooks:
    prek install

# run every hook test
test:
    cd hooks && python3 -B -m unittest discover -p 'test_*.py'

# replay past failing prompts under the global AGENTS.md of each git revision, e.g. `just eval cmp 2d44081^ HEAD`
eval name +revs:
    mkdir -p $HOME/.local/state/claude-eval
    flock $XDG_RUNTIME_DIR/claude-eval.lock systemd-run --user --quiet --wait --collect --slice=bnwork.slice --unit=claude-eval-{{name}} -p MemoryMax=16G -p MemorySwapMax=0 -p RuntimeMaxSec=6h -p StandardOutput=append:$HOME/.local/state/claude-eval/{{name}}.log -p StandardError=append:$HOME/.local/state/claude-eval/{{name}}.log {{justfile_directory()}}/eval/drive.sh {{name}} {{revs}}

# patch the newest installed Claude Code now instead of waiting for the daily timer
patch-claude:
    systemctl --user start claude-patch.service
