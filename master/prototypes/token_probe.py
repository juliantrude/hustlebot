"""Multi-subscription probe: does a setup-token session run on the token's own account?

Reads the `/usage` screen with the stored login and with the token, runs one tiny Haiku session with the token
and prints its `rate_limit_event`s. The token is read from a file and never printed.

    uv run python prototypes/token_probe.py ~/.config/hustlebot-proto-token [trusted-folder]
"""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hustlemaster.usage import parse_screen, read_screen, trusted_folder  # noqa: E402

DROP = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")


def env_for(token: str | None) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in DROP}
    if token:
        env["CLAUDE_CODE_OAUTH_TOKEN"] = token
    return env


def screen(label: str, cwd: Path, token: str | None) -> None:
    try:
        text = read_screen(cwd, env=env_for(token))
    except Exception as err:  # noqa: BLE001
        print(f"[{label}] screen failed: {err}")
        return
    print(f"[{label}] screen:\n" + "\n".join("    " + line for line in text.splitlines()[-30:]))
    try:
        print(f"[{label}] parsed: {parse_screen(text)}")
    except Exception as err:  # noqa: BLE001
        print(f"[{label}] parse failed: {err}")


def session(token: str, cwd: Path) -> None:
    argv = ["claude", "-p", "Reply with the single word: ok", "--model", "haiku", "--output-format", "stream-json",
            "--verbose", "--max-turns", "1"]
    proc = subprocess.run(argv, cwd=cwd, env=env_for(token), stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, timeout=180)
    print(f"[token] session exit {proc.returncode}")
    for line in proc.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get("type")
        if kind == "rate_limit_event":
            print("[token] rate_limit_event:", json.dumps(event)[:1500])
        elif kind == "system" and event.get("subtype") == "init":
            print("[token] init apiKeySource:", event.get("apiKeySource"), "model:", event.get("model"))
        elif kind == "result":
            print("[token] result:", {k: event.get(k) for k in ("subtype", "is_error", "total_cost_usd", "result")})
    if proc.stderr.strip():
        print("[token] stderr:", proc.stderr.strip()[-800:])


def main() -> None:
    token = Path(sys.argv[1]).expanduser().read_text().strip()
    cwd = Path(sys.argv[2]) if len(sys.argv) > 2 else trusted_folder([Path.cwd()]) or Path.cwd()
    print("cwd:", cwd)
    screen("login", cwd, None)
    screen("token", cwd, token)
    session(token, cwd)
    screen("token after", cwd, token)


if __name__ == "__main__":
    main()
