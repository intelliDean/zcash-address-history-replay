# Zcash Testnet wallet-server pilot

How many node calls does Go lightwalletd make to answer one transparent-address history request? For a public funding address with 32 transactions in the selected block range, the reference server made **33 calls** in a local replay. They comprised one `getaddresstxids` and 32 `getrawtransaction` calls. For another public funding address with zero transactions in the same range, it made **one** `getaddresstxids` call.

## Results

The transaction counts and sizes came from the public `GetTaddressTransactions` endpoint on November 21, 2026. The final column was measured separately by running the unmodified Go lightwalletd v0.6.2 executable against a local read-only JSON-RPC server that served the recorded Testnet transactions.

| ZIP 214 Testnet funding recipient | Inclusive block heights | Transactions returned live | Transaction body bytes | Node calls counted in local replay |
|---|---|---:|---:|---:|
| Zcash Foundation, revision 0 | 2,000,001 | 1 | 206 | 2 |
| Zcash Foundation, revision 0 | 2,000,001–2,000,032 | 32 | 6,592 | 33 |
| Financial Privacy Foundation for ZCG, revisions 1 and 2 | 2,000,001 | 0 | 0 | 1 |
| Financial Privacy Foundation for ZCG, revisions 1 and 2 | 2,000,001–2,000,032 | 0 | 0 | 1 |

Each row represents one client history request. The byte totals cover serialized transaction bodies. The node counters start after the local reference server is ready and cover only the handling of that request. The two addresses were chosen to give a known active and empty history. They establish the call pattern for these cases. Typical wallet activity, phone restore times, CPU use, disk I/O and differences among wallet servers remain unmeasured. [ZIP 214 Testnet recipients](https://zips.z.cash/zip-0214) · [Reference server implementation](https://github.com/zcash/lightwalletd/blob/f8fe2cca7ede03b1f06b1d637a2ab467d151b79d/frontend/service.go#L206)

## Files to inspect

| File | What it contains |
|---|---|
| [testnet-result.json](testnet-result.json) | The public server’s reported versions, first and last block hashes, and the counts, byte totals and SHA-256 digests for each address history. The field beginning `modeled_node_calls` is a calculation. |
| [testnet-fixture.json](testnet-fixture.json) | The captured inputs for a local replay. It includes the compact-block hashes, coinbase transaction IDs, address-history transaction bodies and the first and last transaction lookups by ID. Both lookup methods used the same public provider. |
| [reference-result.json](reference-result.json) | The actual method counts from the reference executable for all four requests. |

## Setup

Extract the ZIP and open the `zcash-wallet-server-pilot` directory containing this README. The commands below use a Linux shell. They were verified on Linux x86-64 with Python 3.12 and an HTTP/2-enabled curl. On a Windows x86-64 PC, a WSL 2 Linux distribution provides this shell. Check that `curl --version` lists `HTTP2`. The scripts require Python 3.10 or newer and the pinned protobuf package. [Windows Subsystem for Linux](https://learn.microsoft.com/en-us/windows/wsl/about)

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

## Repeat the node counts locally

Obtain the pinned Linux/amd64 reference executable. If you use Docker, the following commands copy it from the image used by Zinder’s parity workflow. An existing copy with the same SHA-256 also works. [Upstream image pin](https://github.com/ZcashFoundation/zinder/blob/v0.22.0/.github/workflows/parity-compat.yml)

```sh
image_ref='electriccoinco/lightwalletd:v0.6.2@sha256:75e5742df686094556abef66e69c37bc114de23a0706712aee324f332ca52951'
fixture_container=$(docker create --platform linux/amd64 "$image_ref")
docker cp "$fixture_container:/usr/local/bin/lightwalletd" ./lightwalletd
docker rm "$fixture_container"
```

```sh
echo '16b43cacd9d5e7b3938ee59fe43ed91e9f0ddb29f2cd3990e7ee28eedefc3a0e  lightwalletd' | sha256sum -c -
echo '02cfeaafdfc269d483b45e689667445418f864b31ac39f35fca7b53b871f52e7  testnet-fixture.json' | sha256sum -c -
.venv/bin/python reference_replay.py --binary ./lightwalletd --fixture testnet-fixture.json --check reference-result.json
```

Once the dependencies and binary are installed, this command uses loopback connections only. It checks the block range and links, the boundary hashes, and the count, byte total and digest of each history against the saved live result. It also compares the first and last transaction bodies to the separate lookups captured by ID. It then starts lightwalletd, sends four history requests, verifies the transaction bodies returned and counts the methods called. Success prints JSON and exits with status zero.

## Repeat against public Testnet

```sh
.venv/bin/python pilot.py --check testnet-result.json
.venv/bin/python reference_replay.py --binary ./lightwalletd --check reference-result.json --save-fixture fresh-fixture.json
```

The first command checks the historical evidence at `https://testnet.zec.rocks`. The provider can change its software version while returning identical historical data. The second command fetches fresh inputs, uses `GetTransaction` to check the two boundary transactions by ID, repeats the local counts and writes the verified inputs to `fresh-fixture.json`. A public endpoint timeout leaves the live check incomplete. The bundled fixture remains available for the local replay. To check the historical responses at another compatible Testnet URL, supply `--endpoint` to `pilot.py`. The reference report’s exact comparison includes the public source URL.

The proposed grant would extend this work to funded wallet restores on physical Android and iPhone devices using Go lightwalletd, Zinder and Zingod. It would measure when the expected balance becomes spendable and when shielded scanning and transparent discovery finish. [Zinder’s physical-device measurement request](https://github.com/ZcashFoundation/zinder/issues/373)

The pilot scripts are [MIT licensed](LICENSE). The included [protocol schemas](https://github.com/zcash/lightwallet-protocol/tree/299805c19011a027d2c48c5e912dd05041f76156/walletrpc) and generated Python bindings carry the [upstream license](protocol/LICENSE). The bindings were generated with grpcio-tools 1.85.3.
