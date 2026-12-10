import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from private_profile import violation

HOOK = Path(__file__).with_name("private_profile.py")


def run_hook(command, tool="Bash"):
    out = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps({"tool_name": tool, "tool_input": {"command": command}}),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else None


class PrivateProfileTest(unittest.TestCase):
    def test_gamescope_without_private_config_is_denied(self):
        self.assertEqual(run_hook("gamescope --backend headless -- ./cataclysm-bn-tiles --userdir ud/"), "deny")

    def test_userdir_without_configdir_is_denied(self):
        self.assertIsNotNone(violation("./cataclysm-bn-tiles --userdir ud/ --world test"))

    def test_game_binary_run_by_path_is_denied(self):
        # `--check-mods` without --configdir appended to the user's ~/.config/cataclysm-bn/debug.log
        self.assertIsNotNone(violation("env -u DISPLAY ./out/build/linux-full/src/cataclysm-bn-tiles --check-mods"))
        self.assertIsNotNone(violation("cd before && timeout 60 ./cataclysm-bn"))
        self.assertIsNone(violation("./out/build/linux-curses/src/cataclysm-bn --check-mods --configdir ud/config/"))
        for command in ("./cataclysm-bn-tiles 2>&1 | tail", "strace -f -o log ./b/cataclysm-bn-tiles --check-mods",
                        "env -u WAYLAND_DISPLAY timeout 900 SDL_VIDEO_DRIVER=x ./b/cataclysm-bn-tiles --lua-doc d",
                        "timeout -k 5 60 ./b/cataclysm-bn-tiles --check-mods", "/usr/bin/time -v ./b/cataclysm-bn",
                        "flock /run/l.lock systemd-run --user --wait -p MemoryMax=8G ./b/cataclysm-bn --check-mods",
                        "if ./b/cataclysm-bn --check-mods; then :; fi", "$(pwd)/b/cataclysm-bn --check-mods",
                        "./out/*/src/cataclysm-bn", "/home/u/wt/feat@x/cataclysm-bn"):
            self.assertIsNotNone(violation(command), command)

    def test_build_target_or_copy_of_game_binary_passes(self):
        self.assertIsNone(violation("cmake --build out/build/linux-full --target cataclysm-bn-tiles cata_test-tiles"))
        self.assertIsNone(violation('cp out/build/linux-curses/src/cataclysm-bn "$2/"'))
        self.assertIsNone(violation("./out/build/linux-full/tests/cata_test-tiles -w NoTests"))

    def test_game_binary_as_argument_or_info_flag_passes(self):
        # A path read by another tool, a data directory, and --help, --version or --paths start no profile access.
        for command in ("ldd ./cataclysm-bn-tiles", "find src -newer out/build/linux-curses/src/cataclysm-bn -type f",
                        "cd ~/.local/share/cataclysm-bn", "D=~/.local/share/cataclysm-bn",
                        "ninja -C out/build/linux-full src/cataclysm-bn-tiles", "./b/cataclysm-bn-tiles --help | head",
                        "env -u DISPLAY timeout 30 ./b/cataclysm-bn --version", "./b/cataclysm-bn --paths",
                        "ls -l out/build/linux-curses/src/cataclysm-bn\necho done",
                        "bash run_game.sh a b /x/out/build/linux-full/src/cataclysm-bn-tiles",
                        "python3 - <<'EOF'\nold='  check(\"./cataclysm-bn-tiles --check-mods\")'\nEOF",
                        "python3 - <<'EOF'\nkey='src' if '/cataclysm' in k else 'x'\nEOF"):
            self.assertIsNone(violation(command), command)

    def test_configdir_or_xdg_config_home_passes(self):
        self.assertIsNone(violation("gamescope -- game --userdir ud/ --configdir ud/config/"))
        self.assertIsNone(violation("XDG_CONFIG_HOME=/tmp/x gamescope -- godot"))
        self.assertIsNone(violation("env HOME=/tmp/h xvfb-run app"))

    def test_launch_inside_a_named_script_is_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp, "live.rs")
            script.write_text('Command::new("gamescope").args(["--", "game", "--userdir", ud]);')
            self.assertEqual(run_hook(f"cargo +nightly -Zscript {script} game"), "deny")
            script.write_text('Command::new("gamescope").args(["--", "game", "--configdir", cfg]);')
            self.assertIsNone(run_hook(f"cargo +nightly -Zscript {script} game"))

    def test_tilde_token_without_such_user_passes(self):
        # "~nouser/x" has no home directory; expanduser raises RuntimeError, so read the token as a plain path
        self.assertIsNone(run_hook("ls ~nouser/x.py ~~"))

    def test_process_listings_and_searches_pass(self):
        self.assertIsNone(run_hook("pgrep -af -i 'bluearchive|gamescope' | cut -c1-200"))
        self.assertIsNone(run_hook("ps -eo pid,args | rg -i 'proton|gamescope' | rg -v rg"))
        self.assertIsNone(run_hook(f"rg -n userdir {HOOK} | head"))
        self.assertIsNone(run_hook("cat > run.sh <<'EOF'\ngamescope -- game --userdir ud/\nEOF"))

    def test_launch_after_a_search_or_inside_a_heredoc_is_denied(self):
        self.assertEqual(run_hook("pgrep gamescope || gamescope -- game"), "deny")
        self.assertEqual(run_hook("env -u DISPLAY gamescope -- game"), "deny")
        self.assertEqual(run_hook("python3 - <<'EOF'\nsubprocess.run(['xvfb-run', 'app'])\nEOF"), "deny")

    def test_screenshot_of_a_fixed_compositor_socket_is_denied(self):
        # gamescope-0 can belong to the user's own game: a capture took the user's screen this way
        launch = 'run.sh --userdir "$u/" --configdir "$u/config/"\n'
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp, "drive.sh")
            script.write_text(launch + 'GAMESCOPE_WAYLAND_DISPLAY=gamescope-0 \\\n  gamescopectl screenshot s.png\n')
            self.assertEqual(run_hook(f"bash {script} run"), "deny")
            script.write_text(launch + 'GAMESCOPE_WAYLAND_DISPLAY=$wl gamescopectl screenshot s.png\n')
            self.assertIsNone(run_hook(f"bash {script} run"))

    def test_unrelated_commands_pass(self):
        self.assertIsNone(violation("gamescopectl screenshot shot.png"))
        self.assertIsNone(run_hook("gamescope", tool="Read"))

    def test_java_game_without_user_home_is_denied(self):
        # Java reads its home from passwd, so `HOME=X` let ModTheSpire overwrite ~/.config/ModTheSpire/mod_lists.json.
        launch = 'HOME="$P/home" gamescope --backend headless -- "$P/jre/bin/java" -jar "$P/ModTheSpire.jar" --mods m'
        self.assertEqual(run_hook(launch), "deny")
        self.assertIsNotNone(violation("java -jar ./ModTheSpire.jar --help | head"))
        self.assertIsNotNone(violation("cd g && ./jre/bin/java -cp desktop-1.0.jar com.megacrit.cardcrawl.desktop.DesktopLauncher"))
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "launch.sh"
            script.write_text(launch + "\n")
            self.assertEqual(run_hook(f"sh {script} p"), "deny")
            script.write_text(launch.replace("java\" -jar", "java\" -Duser.home=\"$P/home\" -jar") + "\n")
            self.assertIsNone(run_hook(f"sh {script} p"))

    def test_java_build_tools_pass(self):
        self.assertIsNone(violation("JAVA_HOME=~/.local/share/mise/installs/java/17 ./gradlew test"))
        self.assertIsNone(violation("unzip -o desktop-1.0.jar 'com/x.class' -d out"))


class CmakePresetTest(unittest.TestCase):
    def test_preset_configure_needs_absolute_compiler(self):
        from cmake_preset import violation as preset_violation
        self.assertIsNotNone(preset_violation("cmake --preset linux-full -DTILES=ON"))
        self.assertIsNone(preset_violation(
            "PATH=/usr/bin:$PATH cmake --preset linux-full -DCMAKE_C_COMPILER=/usr/bin/clang "
            "-DCMAKE_CXX_COMPILER=/usr/bin/clang++ -U CMAKE_RUNTIME_OUTPUT_DIRECTORY"))
        self.assertIsNotNone(preset_violation(
            "cmake --preset linux-full -DCMAKE_CXX_COMPILER=/usr/bin/clang++"))
        self.assertIsNone(preset_violation("cmake --build --preset linux-full --target x"))

    def test_allows_preset_text_in_searches_and_heredoc_data(self):
        from cmake_preset import violation as preset_violation
        self.assertIsNone(preset_violation("cd hooks && rg -n 'ci-curses|cmake --preset' *.py | head"))
        self.assertIsNone(preset_violation(
            "cat > wf.yml <<'EOF'\n  run: |\n    cmake --preset ci-curses -DTILES=OFF\nEOF\necho ok"))

    def test_denies_preset_configure_inside_compound_lines_and_shell_heredocs(self):
        from cmake_preset import violation as preset_violation
        self.assertIsNotNone(preset_violation("cd out && cmake --preset linux-full -DTILES=ON"))
        self.assertIsNotNone(preset_violation("if true; then cmake --preset linux-full; fi"))
        self.assertIsNotNone(preset_violation("bash <<'EOF'\ncmake --preset linux-full\nEOF"))
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "build.py"
            script.write_text('subprocess.run("cmake --preset linux-full", shell=True)\n')
            self.assertIsNotNone(preset_violation(f"python3 {script}"))
        self.assertIsNone(preset_violation(
            "PATH=/usr/bin:$PATH cmake --preset linux-full -DCMAKE_C_COMPILER=/usr/bin/clang \\\n"
            "  -DCMAKE_CXX_COMPILER=/usr/bin/clang++ -U CMAKE_RUNTIME_OUTPUT_DIRECTORY"))


if __name__ == "__main__":
    unittest.main()
