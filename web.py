#!/usr/bin/env python3
import argparse
import os

from web_app.server import run


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the Subtitle Pipeline web UI.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8787, type=int)
    parser.add_argument(
        "--hf-endpoint",
        default=os.environ.get("HF_ENDPOINT", "https://hf-mirror.com"),
        help="Hugging Face endpoint used by faster-whisper model downloads.",
    )
    args = parser.parse_args()
    os.environ.setdefault("HF_ENDPOINT", args.hf_endpoint)
    run(args.host, args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
