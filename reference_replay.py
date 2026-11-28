"""Count actual calls from the reference lightwalletd executable on recorded Testnet data."""
import argparse
from collections import Counter
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time

from pilot import FIRST, LAST, METHOD, RECIPIENTS, compact, history_digest, messages, one, rpc

REFERENCE_COMMIT = "f8fe2cca7ede03b1f06b1d637a2ab467d151b79d"


def history(endpoint, address, end):
    window = rpc.BlockRange(start=rpc.BlockID(height=FIRST), end=rpc.BlockID(height=end))
    request = rpc.TransparentAddressBlockFilter(address=address, range=window)
    return list(messages(endpoint, METHOD, request, rpc.RawTransaction))


def capture_fixture(endpoint):
    if one(endpoint, "GetLightdInfo", rpc.Empty(), rpc.LightdInfo).chainName != "test":
        raise ValueError("expected Testnet")
    window = rpc.BlockRange(start=rpc.BlockID(height=FIRST), end=rpc.BlockID(height=LAST),
                            poolTypes=[rpc.TRANSPARENT])
    blocks = []
    for block in messages(endpoint, "GetBlockRange", window, compact.CompactBlock):
        coinbase, = (tx for tx in block.vtx if tx.index == 0)
        blocks.append({"height": block.height, "hash": block.hash[::-1].hex(),
                       "previous_hash": block.prevHash[::-1].hex(), "coinbase_txid": coinbase.txid[::-1].hex()})
    if len(blocks) != LAST - FIRST + 1:
        raise ValueError("missing compact blocks")
    histories = {}
    for label, address in RECIPIENTS.items():
        histories[label] = [{"height": row.height, "hex": row.data.hex()}
                            for row in history(endpoint, address, LAST)]
    boundary_lookups = []
    for block in (blocks[0], blocks[-1]):
        txid = block["coinbase_txid"]
        request = rpc.TxFilter(hash=bytes.fromhex(txid)[::-1])
        row = one(endpoint, "GetTransaction", request, rpc.RawTransaction)
        boundary_lookups.append({"txid": txid, "height": row.height, "hex": row.data.hex()})
    return {"format_version": 1, "network": "test", "public_source": endpoint, "blocks": blocks,
            "histories": histories, "boundary_lookups": boundary_lookups}


def prepare_fixture(recording, evidence):
    if recording["format_version"] != 1 or recording["network"] != "test":
        raise ValueError("expected a version 1 Testnet recording")
    if (evidence["method"], evidence["first_height"], evidence["last_height"],
            evidence["contiguous_linked_blocks"]) != (METHOD, FIRST, LAST, LAST - FIRST + 1):
        raise ValueError("saved evidence does not describe the requested method and block range")
    saved_cases = {(case["fixture"], case["blocks_requested"]): case for case in evidence["cases"]}
    expected_cases = {(label, blocks) for label in RECIPIENTS for blocks in (1, LAST - FIRST + 1)}
    if set(saved_cases) != expected_cases or len(evidence["cases"]) != len(expected_cases):
        raise ValueError("saved evidence must contain one result for each of the four address and range pairs")
    blocks = recording["blocks"]
    if [b["height"] for b in blocks] != list(range(FIRST, LAST + 1)):
        raise ValueError("unexpected compact block sequence")
    if any(b["previous_hash"] != a["hash"] for a, b in zip(blocks, blocks[1:])):
        raise ValueError("block linkage differs")
    if (blocks[0]["hash"], blocks[-1]["hash"]) != (
            evidence["first_display_hash"], evidence["last_display_hash"]):
        raise ValueError("chain boundary hashes differ from the saved live result")
    # These fixed historical payments were made by the coinbase (index zero).
    coinbases = {b["height"]: b["coinbase_txid"] for b in blocks}
    by_address = {}
    transactions = {}
    for label, address in RECIPIENTS.items():
        rows = recording["histories"][label]
        heights = [row["height"] for row in rows]
        if len(set(heights)) != len(rows) or any(height not in coinbases for height in heights):
            raise ValueError("expected at most one coinbase per height in the fixed window")
        for end in (FIRST, LAST):
            entries = [(row["height"], bytes.fromhex(row["hex"])) for row in rows if row["height"] <= end]
            saved = saved_cases[label, end - FIRST + 1]
            if (len(entries) != saved["observed_transactions"]
                    or sum(len(body) for _, body in entries) != saved["observed_transaction_body_bytes"]
                    or history_digest(entries) != saved["history_response_sha256"]):
                raise ValueError(f"transaction history differs from the saved result for {label} through {end}")
        by_address[address] = []
        for row in rows:
            txid = coinbases[row["height"]]
            # Every coinbase in this historical range is v4 and uses SHA-256d.
            body = bytes.fromhex(row["hex"])
            if body[:4] != bytes.fromhex("04000080"):
                raise ValueError(f"expected a v4 transaction at height {row['height']}")
            body_txid = hashlib.sha256(hashlib.sha256(body).digest()).digest()[::-1].hex()
            if body_txid != txid:
                raise ValueError(f"coinbase transaction ID differs from its body at height {row['height']}")
            transactions[txid] = row
            by_address[address].append(txid)
    boundary_lookups = recording["boundary_lookups"]
    if [row["height"] for row in boundary_lookups] != [FIRST, LAST]:
        raise ValueError("expected a transaction lookup at each boundary")
    for row in boundary_lookups:
        txid = coinbases[row["height"]]
        if row["txid"] != txid or transactions.get(txid) != {"height": row["height"], "hex": row["hex"]}:
            raise ValueError("history and transaction-by-ID lookup disagree at a boundary")
    return by_address, transactions


def fixture_node(by_address, transactions, calls):
    class ReadOnlyFixture(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = data["method"]
            params = data.get("params", [])
            calls.append(method)
            error = None
            if method == "getblockchaininfo":
                result = {"chain": "test", "blocks": LAST, "estimatedheight": LAST,
                          "upgrades": {"76b809bb": {"activationheight": 280000, "status": "active"}}}
            elif method == "getinfo":
                result = {"build": "recorded-fixture", "subversion": "/Fixture:1/"}
            elif method == "getaddresstxids":
                scope = params[0]
                result = [txid for address in scope["addresses"] for txid in by_address[address]
                          if scope["start"] <= transactions[txid]["height"] <= scope["end"]]
            elif method == "getrawtransaction":
                result = transactions[params[0]]
            else:
                result = None
                error = {"code": -32601, "message": "unsupported fixture method"}
            payload = json.dumps({"result": result, "error": error, "id": data["id"]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    return ThreadingHTTPServer(("127.0.0.1", 0), ReadOnlyFixture)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def replay(binary, recording, evidence):
    version = subprocess.check_output([binary, "version"], text=True)
    if "v0.6.2" not in version or REFERENCE_COMMIT not in version:
        raise ValueError("expected official lightwalletd v0.6.2 at the documented commit")
    by_address, transactions = prepare_fixture(recording, evidence)
    calls = []
    cases = []
    with fixture_node(by_address, transactions, calls) as node, tempfile.TemporaryDirectory() as tmp:
        threading.Thread(target=node.serve_forever, daemon=True).start()
        grpc_port = free_port()
        http_port = free_port()
        while http_port == grpc_port:
            http_port = free_port()
        local = f"http://127.0.0.1:{grpc_port}"
        flags = [binary, "--data-dir", tmp, "--log-file", str(Path(tmp) / "server.log"),
                 "--nocache", "--no-backend-check", "--no-tls-very-insecure",
                 "--grpc-bind-addr", f"127.0.0.1:{grpc_port}", "--http-bind-addr", f"127.0.0.1:{http_port}",
                 "--rpchost", "127.0.0.1", "--rpcport", str(node.server_port),
                 "--rpcuser", "localfixture", "--rpcpassword", "localfixture"]
        with subprocess.Popen(flags, cwd=tmp, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
            try:
                for attempt in range(50):
                    if proc.poll() is not None:
                        raise RuntimeError("reference server exited during startup")
                    try:
                        one(local, "GetLightdInfo", rpc.Empty(), rpc.LightdInfo)
                        break
                    except (subprocess.CalledProcessError, RuntimeError):
                        if attempt == 49:
                            raise
                        time.sleep(0.1)
                for label, address in RECIPIENTS.items():
                    for end in (FIRST, LAST):
                        calls.clear()
                        rows = history(local, address, end)
                        expected = [transactions[k] for k in by_address[address] if transactions[k]["height"] <= end]
                        if [{"height": row.height, "hex": row.data.hex()} for row in rows] != expected:
                            raise ValueError("reference server returned different transactions")
                        counts = dict(sorted(Counter(calls).items()))
                        expected_counts = {"getaddresstxids": 1}
                        if rows:
                            expected_counts["getrawtransaction"] = len(rows)
                        if counts != expected_counts:
                            raise ValueError(f"reference method counts differ: {counts}")
                        cases.append({"fixture": label, "blocks": end - FIRST + 1,
                                      "transactions_returned": len(rows), "observed_node_calls": counts,
                                      "observed_node_call_total": sum(counts.values())})
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                node.shutdown()
    return {"reference_version": "v0.6.2", "reference_commit": REFERENCE_COMMIT,
            "backend": "local read-only JSON-RPC fixture replaying public Testnet transaction bodies",
            "public_source": recording["public_source"],
            "boundary_transaction_checks": len(recording["boundary_lookups"]), "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--endpoint", help="public Testnet URL (default: https://testnet.zec.rocks)")
    source.add_argument("--fixture", type=Path, help="use archived Testnet responses without contacting a provider")
    parser.add_argument("--save-fixture", type=Path, help="save the checked inputs from a live replay")
    parser.add_argument("--evidence", type=Path, default=Path(__file__).with_name("testnet-result.json"))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    if args.fixture and args.save_fixture:
        parser.error("--save-fixture requires a live data source")
    if not args.binary.is_file():
        parser.error(f"reference executable not found: {args.binary}")
    if args.fixture:
        recording = json.loads(args.fixture.read_text())
        print(f"Using archived Testnet inputs from {args.fixture}", file=sys.stderr)
    else:
        recording = capture_fixture(args.endpoint or "https://testnet.zec.rocks")
    report = replay(str(args.binary.resolve()), recording, json.loads(args.evidence.read_text())["evidence"])
    if args.check and json.loads(args.check.read_text()) != report:
        raise SystemExit("FAIL: reference replay differs")
    if args.save_fixture:
        args.save_fixture.write_text(json.dumps(recording, indent=2) + "\n")
    output = json.dumps(report, indent=2) + "\n"
    if args.out:
        args.out.write_text(output)
    print(output, end="")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.CalledProcessError) as error:
        sys.exit(f"Reference replay failed: {error}")
