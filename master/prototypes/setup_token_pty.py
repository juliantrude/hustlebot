"""Multi-subscription probe: drive `claude setup-token` in a pty, the way the dashboard would.

Writes the login link to `<dir>/link`, waits for the code in `<dir>/code`, types it and stores the token in
`<dir>/token` (mode 0600). Never prints the token. The browser is suppressed with BROWSER=true.

    uv run python prototypes/setup_token_pty.py <dir>
"""
import os
import re
import sys
import time
from pathlib import Path

import pexpect
import pyte

ANSI = re.compile(rb"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*(\x07|\x1b\\)|\x1b[@-Z\\-_]")
LINK = re.compile(r"https://claude\.ai/oauth/authorize\?\S+")
TOKEN = re.compile(r"sk-ant-oat\d\d-[A-Za-z0-9_-]{20,}")
COLS, ROWS = 400, 60


def main() -> None:
    work = Path(sys.argv[1])
    work.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")}
    env.update(TERM="xterm-256color", BROWSER="true")
    screen = pyte.Screen(COLS, ROWS)
    stream = pyte.ByteStream(screen)
    raw = bytearray()
    child = pexpect.spawn("claude", ["setup-token"], env=env, dimensions=(ROWS, COLS))

    def pump(seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                chunk = child.read_nonblocking(65536, timeout=0.2)
                raw.extend(chunk)
                stream.feed(chunk)
            except pexpect.TIMEOUT:
                pass

    def plain() -> str:
        return ANSI.sub(b"", bytes(raw)).decode(errors="replace")

    def shown() -> str:
        return "\n".join(line.rstrip() for line in screen.display if line.strip())

    try:
        end = time.monotonic() + 60
        while not LINK.search(shown()) and time.monotonic() < end:
            pump(0.5)
        pump(1)
        link = LINK.search(shown())
        if not link:
            print("no link within 60s; screen:\n" + shown()[-1500:])
            return
        (work / "link").write_text(link.group(0) + "\n")
        print("link written; screen:\n" + TOKEN.sub("<token>", shown())[-1500:], flush=True)
        end = time.monotonic() + 1200
        while not (work / "code").exists() and time.monotonic() < end:
            pump(1)
        if not (work / "code").exists():
            print("no code within 20 min")
            return
        code = (work / "code").read_text().strip()
        (work / "code").unlink()
        child.send(code)
        pump(0.5)
        child.send("\r")
        end = time.monotonic() + 60
        while not TOKEN.search(shown()) and time.monotonic() < end:
            pump(0.5)
        token = TOKEN.search(shown())
        if not token:
            print("no token within 60s; screen:\n" + shown()[-1500:])
            return
        path = work / "token"
        path.touch(mode=0o600)
        path.write_text(token.group(0) + "\n")
        print(f"token captured ({len(token.group(0))} chars); screen after:\n" + TOKEN.sub("<token>", shown())[-800:])
    finally:
        child.close(force=True)


if __name__ == "__main__":
    main()
