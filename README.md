# Zcash address-history replay

Go lightwalletd v0.6.2 made **33 node calls** to return 32 transactions for one public Testnet address in a local replay. It called `getaddresstxids` once and `getrawtransaction` once per transaction. The same request for an address with no transactions in those blocks made **one node call**.

## Results

The transaction counts and sizes came from the public `GetTaddressTransactions` endpoint on November 21, 2026. The final column was measured separately by running the unmodified Go lightwalletd v0.6.2 executable against a local read-only JSON-RPC server that served the recorded Testnet transactions.

| ZIP 214 Testnet funding recipient | Inclusive block heights | Transactions returned live | Transaction body bytes | Node calls counted in local replay |
|---|---|---:|---:|---:|
| Zcash Foundation, revision 0 | 2,000,001 | 1 | 206 | 2 |
| Zcash Foundation, revision 0 | 2,000,001–2,000,032 | 32 | 6,592 | 33 |
| Financial Privacy Foundation for ZCG, revisions 1 and 2 | 2,000,001 | 0 | 0 | 1 |
| Financial Privacy Foundation for ZCG, revisions 1 and 2 | 2,000,001–2,000,032 | 0 | 0 | 1 |

Each row is one client request. Bytes count transaction bodies. The local counter starts after the reference server is ready. The active address received one coinbase payment in each block. The other address had no activity in this range. These two public funding addresses let anyone repeat the comparison. [ZIP 214 recipients](https://zips.z.cash/zip-0214) · [Go implementation](https://github.com/zcash/lightwalletd/blob/f8fe2cca7ede03b1f06b1d637a2ab467d151b79d/frontend/service.go#L206)

## Files to inspect

| File | What it contains |
|---|---|
| [testnet-result.json](testnet-result.json) | The public server’s reported versions, first and last block hashes, and the counts, byte totals and SHA-256 digests for each address history. The field beginning `modeled_node_calls` is a calculation. |
| [testnet-fixture.json](testnet-fixture.json) | The captured inputs for a local replay. It includes the compact-block hashes, coinbase transaction IDs, address-history transaction bodies and the first and last transaction lookups by ID. Both lookup methods used the same public provider. |
| [reference-result.json](reference-result.json) | The actual method counts from the reference executable for all four requests. |

## Setup

Clone the repository or extract the ZIP. Run the commands from the directory containing `pilot.py` and `requirements.txt`. The reference executable is for Linux x86-64. On a Windows x86-64 PC, run it in a WSL 2 Linux distribution. Use Python 3.10 or newer and check that `curl --version` lists `HTTP2`. This replay was tested with Python 3.12. [Windows Subsystem for Linux](https://learn.microsoft.com/en-us/windows/wsl/about)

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

The replay runs on loopback after setup. It checks the saved block range and links, the first and last block hashes, and each history’s count, byte total and digest. It computes the transaction ID from each of the 32 recorded v4 coinbase bodies and checks it against the corresponding compact block. The two boundary transactions also have separate lookups by ID from the same provider. A successful replay prints a JSON report with call totals of **2, 33, 1 and 1**, in table order.

## Repeat against public Testnet

```sh
.venv/bin/python pilot.py --check testnet-result.json
.venv/bin/python reference_replay.py --binary ./lightwalletd --check reference-result.json --save-fixture fresh-fixture.json
```

The first command checks the historical evidence at `https://testnet.zec.rocks`. The provider can change its software version while returning identical historical data. The second command fetches fresh inputs, uses `GetTransaction` to check the two boundary transactions by ID, repeats the local counts and writes the verified inputs to `fresh-fixture.json`. A public endpoint timeout leaves the live check incomplete. The bundled fixture remains available for the local replay. To check the historical responses at another compatible Testnet URL, supply `--endpoint` to `pilot.py`. The reference report’s exact comparison includes the public source URL.

The pilot measures this one server method. The proposed Android and iPhone work would time when Zodl first reports funds available to spend, when shielded scanning reaches the target block and when transparent discovery finishes. It would also check payments and balances across Go lightwalletd, Zinder and Zingod. [Grant application](https://github.com/ZcashCommunityGrants/zcashcommunitygrants/issues/591) · [Zinder’s phone measurement request](https://github.com/ZcashFoundation/zinder/issues/373)

The pilot scripts are [MIT licensed](LICENSE). The included [protocol schemas](https://github.com/zcash/lightwallet-protocol/tree/299805c19011a027d2c48c5e912dd05041f76156/walletrpc) and generated Python bindings carry the [upstream license](protocol/LICENSE). The bindings were generated with grpcio-tools 1.85.3.
