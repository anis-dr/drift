"""Exercise Blood 0.0.22 contracts in isolation. Never run Drift or touch its state."""

from pathlib import Path
import os
import subprocess
import tempfile


def exercise(value, violation):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "package.blood").write_text('Package { name: "probe", entry: "probe.main" }\n')
        (root / "probe.blood").write_text(f"""namespace probe
priv fn checked(n: i64) -> i64 requires n >= 0 ensures {{ result => result > 0 }} {{ n }}
pub fn main() -> u8 {{ let _ = checked({value}); 0 }}
""")
        (root / "probe_tests.blood").write_text('namespace probe\ntest "contract" { assert main() == 0 }\n')

        def run(*args):
            return subprocess.run(args, cwd=root, text=True, env=dict(os.environ, BLOOD_NO_VERDICT_CACHE="1"),
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)

        for mode in ("--dev", "--release"):
            build = run("blood", "build", mode)
            assert build.returncode == 0, build.stdout
            for command in [("./probe",), ("blood", "test", "--engine", "native", mode)]:
                result = run(*command)
                print(mode, command[0], result.returncode, violation, flush=True)
                assert result.returncode != 0 and violation in result.stdout, result.stdout


if __name__ == "__main__":
    exercise(-1, "requires_violation")
    exercise(0, "ensures_violation")
