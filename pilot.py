"""Measure a transparent-history request on fixed, public Zcash Testnet fixtures."""
import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "protocol"))
import compact_formats_pb2 as compact
import service_pb2 as rpc


FIRST = 2_000_001
LAST = 2_000_032
METHOD = "GetTaddressTransactions"
SERVICE = "cash.z.wallet.sdk.rpc.CompactTxStreamer"
# Consensus-published ZIP 214 Testnet recipients. These are public research fixtures.
RECIPIENTS = {
    "ZIP 214 revision 0 foundation recipient": "t27eWDgjFYJGVXmzrXeVjnb5J3uXDM9xH9v",
    "ZIP 214 later funding recipient": "t2HifwjUj9uyxr9bknR8LFuQbc98c3vkXtu",
}


def messages(endpoint, method, request, response_type):
    data = request.SerializeToString()
    frame = bytes([0]) + len(data).to_bytes(4, "big") + data
    if endpoint.startswith("http://127.0.0.1:"):
        transport = ["--http2-prior-knowledge", "--noproxy", "127.0.0.1"]
    else:
        transport = ["--http2"]
    with tempfile.TemporaryDirectory() as tmp:
        headers = Path(tmp) / "headers"
        cmd = [
            "curl", "--disable", "--silent", "--show-error", *transport, "--fail",
            "--connect-timeout", "10", "--max-time", "45", "--dump-header", str(headers),
            "--header", "content-type: application/grpc", "--header", "te: trailers",
            "--data-binary", "@-", f"{endpoint.rstrip('/')}/{SERVICE}/{method}",
        ]
        result = subprocess.run(cmd, input=frame, capture_output=True)
        if result.returncode:
            detail = result.stderr.decode(errors="replace").strip()
            raise RuntimeError(f"{method}: {detail or f'curl exited with status {result.returncode}'}")
        response = result.stdout
        status = re.findall(r"^grpc-status:\s*(\d+)\s*$", headers.read_text(), re.I | re.M)
        if status != ["0"]:
            raise RuntimeError(f"{method} did not complete successfully: {status}")
    offset = 0
    while offset < len(response):
        if len(response) - offset < 5 or response[offset] != 0:
            raise ValueError("invalid or compressed gRPC frame")
        length = int.from_bytes(response[offset + 1:offset + 5], "big")
        offset += 5
        end = offset + length
        if end > len(response):
            raise ValueError("incomplete gRPC message")
        yield response_type.FromString(response[offset:end])
        offset = end


def one(endpoint, method, request, response_type):
    (response,) = messages(endpoint, method, request, response_type)
    return response


def history_digest(entries):
    """Hash each (height, transaction body) pair in a stable order."""
    digest = hashlib.sha256()
    for height, body in sorted(entries):
        digest.update(height.to_bytes(8, "big"))
        digest.update(len(body).to_bytes(4, "big"))
        digest.update(body)
    return digest.hexdigest()


def collect(endpoint):
    info = one(endpoint, "GetLightdInfo", rpc.Empty(), rpc.LightdInfo)
    if info.chainName != "test":
        raise ValueError("expected a Testnet server")
    window = rpc.BlockRange(start=rpc.BlockID(height=FIRST), end=rpc.BlockID(height=LAST))
    compact_blocks = list(messages(endpoint, "GetBlockRange", window, compact.CompactBlock))
    if [b.height for b in compact_blocks] != list(range(FIRST, LAST + 1)):
        raise ValueError("missing or unordered compact blocks")
    if any(len(b.hash) != 32 or len(b.prevHash) != 32 for b in compact_blocks):
        raise ValueError("missing or invalid compact-block hash")
    for previous, current in zip(compact_blocks, compact_blocks[1:]):
        if current.prevHash != previous.hash:
            raise ValueError("compact blocks do not form one chain")
    cases = []
    for label, address in RECIPIENTS.items():
        for end in (FIRST, LAST):
            scope = rpc.BlockRange(start=rpc.BlockID(height=FIRST), end=rpc.BlockID(height=end))
            request = rpc.TransparentAddressBlockFilter(address=address, range=scope)
            rows = list(messages(endpoint, METHOD, request, rpc.RawTransaction))
            if any(not row.data or not FIRST <= row.height <= end for row in rows):
                raise ValueError("empty transaction or response outside the requested range")
            if len({row.data for row in rows}) != len(rows):
                raise ValueError("duplicate transaction body in history")
            cases.append({
                "fixture": label, "blocks_requested": end - FIRST + 1,
                "observed_client_history_calls": 1, "observed_transactions": len(rows),
                "observed_transaction_body_bytes": sum(len(row.data) for row in rows),
                "history_response_sha256": history_digest((row.height, row.data) for row in rows),
                "modeled_node_calls_one_list_plus_one_per_transaction": 1 + len(rows),
            })
    return {
        "endpoint": endpoint, "server_reports": {
            "network": info.chainName, "wallet_server": info.version, "vendor": info.vendor,
            "node": info.zcashdSubversion, "protocol": info.lightwalletProtocolVersion,
        },
        "evidence": {
            "first_height": FIRST, "last_height": LAST, "method": METHOD,
            "first_display_hash": compact_blocks[0].hash[::-1].hex(),
            "last_display_hash": compact_blocks[-1].hash[::-1].hex(),
            "contiguous_linked_blocks": len(compact_blocks), "cases": cases,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", default="https://testnet.zec.rocks")
    parser.add_argument("--check", type=Path, help="compare fixed chain data with a saved result")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = collect(args.endpoint)
    if args.check and result["evidence"] != json.loads(args.check.read_text())["evidence"]:
        raise SystemExit("FAIL: historical evidence differs")
    report = json.dumps(result, indent=2) + "\n"
    if args.out:
        args.out.write_text(report)
    print(report, end="")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        sys.exit(f"Live check failed: {error}")
