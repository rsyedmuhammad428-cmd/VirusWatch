"""Find a Gemini model that is available and fast for YOUR key, right now.

    GEMINI_API_KEY=... python scripts/check_gemini_models.py            # test flash-type models
    GEMINI_API_KEY=... python scripts/check_gemini_models.py MODEL_A MODEL_B

Lists the models your key can call for generateContent, sends one tiny prompt to each candidate
and prints the status and latency. Put the fastest working one in GEMINI_MODEL and the next one
in GEMINI_FALLBACK_MODELS. Standard library only; the key is read from the environment and is
never printed.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = "https://generativelanguage.googleapis.com/v1beta"


def _call(url: str, body: dict | None, key: str, timeout: float):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(  # noqa: S310
        url,
        data=data,
        headers={"x-goog-api-key": key, "Content-Type": "application/json"},
        method="POST" if body is not None else "GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.load(resp)


def main() -> int:
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        print("Set GEMINI_API_KEY in the environment first.")
        return 2
    wanted = sys.argv[1:]
    if not wanted:
        listing = _call(f"{BASE}/models?pageSize=200", None, key, 20)
        names = [
            m["name"].removeprefix("models/")
            for m in listing.get("models", [])
            if "generateContent" in m.get("supportedGenerationMethods", [])
        ]
        wanted = [n for n in names if "flash" in n and "image" not in n and "tts" not in n][:8]
        print(f"{len(names)} models support generateContent; testing: {', '.join(wanted)}\n")
    for model in wanted:
        started = time.monotonic()
        try:
            out = _call(
                f"{BASE}/models/{model}:generateContent",
                {"contents": [{"parts": [{"text": "In one short sentence, what is influenza?"}]}]},
                key,
                30,
            )
            ok = bool(out.get("candidates"))
            status = "OK" if ok else "EMPTY"
        except urllib.error.HTTPError as exc:
            status = f"HTTP {exc.code}"
        except Exception as exc:  # noqa: BLE001
            status = f"ERROR {type(exc).__name__}"
        print(f"{model:40s} {status:12s} {time.monotonic() - started:5.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
