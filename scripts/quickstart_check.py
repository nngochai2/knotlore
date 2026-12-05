# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx>=0.27", "mcp>=1.30,<2"]
# ///
"""The quickstart's acceptance check (ADR-0034, ADR-0040).

Against a running `docker compose up` stack:

1. waits for the backend, then for the seeded sample jobs to finish (any
   failed job or failed document fails the check);
2. asks the knowledge MCP, over Streamable HTTP, `trace_requirement("BR01")`;
3. asserts the answer joins the spec, a work item, a changeset and a file.

    uv run scripts/quickstart_check.py [--budget 300] [--started-at <unix seconds>]

`--started-at` is when `docker compose up` began, so the elapsed time
covers the whole run; without it the clock starts with this script.
`--budget` fails the check when the total exceeds it.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from typing import Any, NoReturn

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

TERMINAL = {"completed", "failed", "cancelled"}


def fail(message: str) -> NoReturn:
    print(f"FAIL: {message}", file=sys.stderr)
    sys.exit(1)


def wait_for_seed(api: str, deadline: float) -> None:
    with httpx.Client(timeout=5) as client:
        while True:
            # The seed creates one Instance per sample source before it starts
            # their jobs (backend/app/sample.py), so the Instances say how many
            # jobs to wait for.
            try:
                instances = client.get(f"{api}/api/instances").json()["instances"]
                jobs: list[dict[str, Any]] = client.get(f"{api}/api/jobs").json()["jobs"]
            except (httpx.HTTPError, ValueError, KeyError):
                instances, jobs = [], []  # the backend isn't up yet
            if instances and len(jobs) >= len(instances) and all(j["status"] in TERMINAL for j in jobs):
                break
            if time.monotonic() > deadline:
                fail(f"the seeded jobs didn't finish in time: {[(j['config_id'], j['status']) for j in jobs]}")
            time.sleep(2)

    for job in jobs:
        failed_docs = [d for d in job["doc_statuses"] if d["outcome"] == "failed"]
        if job["status"] != "completed" or failed_docs:
            fail(f"seeded job {job['config_id']} ended {job['status']}: {job['error'] or failed_docs}")
        print(f"  seeded {job['config_id']}: {len(job['doc_statuses'])} documents")


async def trace(mcp_url: str, req_id: str) -> dict[str, Any]:
    async with streamablehttp_client(mcp_url) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool("trace_requirement", {"req_id": req_id})
    if result.isError or result.structuredContent is None:
        fail(f"trace_requirement failed: {result.content}")
    return dict(result.structuredContent)


def check_answer(answer: dict[str, Any]) -> None:
    specs = [s["source_file"] for s in answer["specified_in"]]
    if "Billing spec.docx" not in specs:
        fail(f"BR01 isn't traced to Billing spec.docx: {specs}")
    if not answer["issues"]:
        fail("BR01 has no work items")
    if not answer["commits"]:
        fail("BR01 has no changesets")
    if not answer["files"]:
        fail("BR01 touches no files")
    print(f"  BR01 is specified in {', '.join(specs)}")
    print(f"  work items: {', '.join(str(i['work_item_id']) for i in answer['issues'])}")
    print(f"  changesets: {', '.join(c['native_id'] for c in answer['commits'])}")
    print(f"  files: {', '.join(f['path'] for f in answer['files'])}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--mcp", default="http://127.0.0.1:8765/mcp")
    parser.add_argument("--budget", type=float, default=300, help="seconds; 0 disables the limit")
    parser.add_argument("--started-at", type=float, default=None, help="unix time `docker compose up` began")
    args = parser.parse_args()

    started = args.started_at if args.started_at is not None else time.time()
    # Stop waiting once the budget is spent (10 minutes when it's disabled).
    remaining = args.budget - (time.time() - started) if args.budget else 600
    deadline = time.monotonic() + max(remaining, 0)

    print("Waiting for the sample project to be ingested...")
    wait_for_seed(args.api, deadline)
    print("Asking the knowledge MCP: trace_requirement('BR01')")
    check_answer(asyncio.run(trace(args.mcp, "BR01")))

    elapsed = time.time() - started
    print(f"Traceability answer after {elapsed:.0f}s")
    if args.budget and elapsed > args.budget:
        fail(f"took {elapsed:.0f}s, over the {args.budget:.0f}s budget")
    print("OK")


if __name__ == "__main__":
    main()
