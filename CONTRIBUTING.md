# Contributing

Install the dependencies in the README and run the fixture tests.

```sh
.venv/bin/python -m unittest -v test_reference_replay
```

The tests use the bundled Testnet data. If a change affects the RPCs or counts, also run the README’s local lightwalletd replay and include the affected row and method counts in your pull request. For changes to the recorded inputs, identify the public endpoint and block range so another contributor can repeat the capture.

For changes to the protocol files, name the upstream revision and preserve its license. [Zcash contribution and style guidance](https://github.com/zcash/librustzcash/blob/main/CONTRIBUTING.md#styleguides)
