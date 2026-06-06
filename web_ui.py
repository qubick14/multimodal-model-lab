import argparse
from pathlib import Path

from multimodal_tester.webapp import run_server


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the local multimodal model Web UI.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=7860)
    args = parser.parse_args()
    run_server(Path(__file__).resolve().parent, host=args.host, port=args.port)
