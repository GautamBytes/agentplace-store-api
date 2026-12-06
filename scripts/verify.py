"""Run the real HTTP server against isolated synthetic data and save evidence."""

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def request(base, path, token=None, method="GET"):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    req = Request(base + path, headers=headers, method=method)
    try:
        with urlopen(req, timeout=5) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "evidence/http-results.json")
    parser.add_argument(
        "--entrypoint",
        choices=["store.api:create_app", "app:app"],
        default="store.api:create_app",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="agentplace-verify-") as temp:
        token, stock_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        env = {
            **os.environ,
            "STORE_CUSTOMER_TOKEN": token,
            "STORE_STOCK_TOKEN": stock_token,
            "STORE_DATABASE": str(Path(temp) / "store.sqlite3"),
        }
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        with (Path(temp) / "server.log").open("w+") as log:
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    args.entrypoint,
                    *(["--factory"] if args.entrypoint == "store.api:create_app" else []),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--no-access-log",
                ],
                cwd=ROOT,
                env=env,
                stdout=log,
                stderr=log,
            )
            try:
                for _ in range(100):
                    if process.poll() is not None:
                        log.seek(0)
                        raise RuntimeError("Server failed to start: " + log.read())
                    try:
                        if request(base, "/healthz")[0] == 200:
                            break
                    except OSError:
                        pass
                    time.sleep(0.1)
                else:
                    raise RuntimeError("Server readiness timed out.")
                cases = [
                    ("in_stock", "/v1/products/p_001/stock", token, 200, "stock", 12),
                    ("out_of_stock", "/v1/products/p_002/stock", token, 200, "stock", 0),
                    ("owned_order", "/v1/orders/o_003/status", token, 200, "status", "shipped"),
                    (
                        "unknown_product",
                        "/v1/products/p_999/stock",
                        token,
                        404,
                        "error",
                        "product_not_found",
                    ),
                    (
                        "unknown_order",
                        "/v1/orders/o_999/status",
                        token,
                        404,
                        "error",
                        "order_not_found",
                    ),
                    (
                        "invalid_id",
                        "/v1/products/not-an-id/stock",
                        token,
                        422,
                        "error",
                        "invalid_id",
                    ),
                    (
                        "missing_token",
                        "/v1/products/p_001/stock",
                        None,
                        401,
                        "error",
                        "unauthorized",
                    ),
                    (
                        "invalid_token",
                        "/v1/products/p_001/stock",
                        "wrong",
                        401,
                        "error",
                        "unauthorized",
                    ),
                    (
                        "forbidden_scope",
                        "/v1/orders/o_001/status",
                        stock_token,
                        403,
                        "error",
                        "forbidden",
                    ),
                    (
                        "another_customer",
                        "/v1/orders/o_006/status",
                        token,
                        404,
                        "error",
                        "order_not_found",
                    ),
                ]
                results = []
                for name, path, auth, expected_status, field, expected in cases:
                    status, body = request(base, path, auth)
                    actual = body.get(field)
                    if field == "error":
                        actual = actual.get("code") if isinstance(actual, dict) else None
                    passed = status == expected_status and actual == expected
                    results.append(
                        {
                            "case": name,
                            "method": "GET",
                            "path": path,
                            "expected_status": expected_status,
                            "actual_status": status,
                            "response": body,
                            "passed": passed,
                        }
                    )
                report = {
                    "recorded_at": datetime.now(UTC).isoformat(),
                    "surface": "real Uvicorn HTTP server on loopback, temporary SQLite database",
                    "entrypoint": args.entrypoint,
                    "agent_testing": "Not covered by this HTTP check. See separate Luna evidence.",
                    "passed": all(r["passed"] for r in results),
                    "cases": results,
                }
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(json.dumps(report, indent=2) + "\n")
                print(f"HTTP checks: {sum(r['passed'] for r in results)}/{len(results)} passed")
                print(args.output)
                if not report["passed"]:
                    raise SystemExit(1)
            finally:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


if __name__ == "__main__":
    main()
