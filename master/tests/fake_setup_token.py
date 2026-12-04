#!/usr/bin/env python3
"""A stand-in for `claude setup-token`: shows a login link and an input box, takes a code, prints a token.

FAKE_SETUP_MODE: `ok` (a code ending in `#state` gives the token), `nolink` (prints an error and exits),
`refuse` (any code is rejected). FAKE_SETUP_LOG: if set, the code typed is written there, with the BROWSER seen.
"""

import os
import sys

mode = os.environ.get("FAKE_SETUP_MODE", "ok")
print("Welcome to Claude Code")
if mode == "nolink":
    print("error: could not reach claude.ai")
    sys.exit(1)
print("This will guide you through long-lived (1-year) auth token setup for your Claude account.")
print("Browser didn't open? Use the URL below to sign in (c to copy)")
print("https://claude.ai/oauth/authorize?Abc123state")
print("Paste code here if prompted")
print("> ", end="", flush=True)
code = sys.stdin.readline().strip()
if log := os.environ.get("FAKE_SETUP_LOG"):
    with open(log, "w") as f:
        f.write(f"{code}\n{os.environ.get('BROWSER')}\n{os.environ.get('ANTHROPIC_API_KEY')}\n")
if mode == "refuse" or "#" not in code:
    print("OAuth error: invalid code")
    sys.exit(1)
print(" ✔ Long-lived authentication token created")
print(" Your OAuth token (valid for 1 year):")
print(" sk-ant-oat01-" + "k" * 60)
print(" Store this token securely. You won't be able to see it again.")
