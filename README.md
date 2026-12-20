# upgradediff

[![ci](https://github.com/bugshunter666/upgradediff/actions/workflows/ci.yml/badge.svg)](https://github.com/bugshunter666/upgradediff/actions/workflows/ci.yml)

What an upgrade changes, read from the deployed bytecode: which functions stop existing, which appear, and whether the proxy actually points at the new code.

```
pipx install git+https://github.com/bugshunter666/upgradediff
```

An upgrade is the one change that can break a live contract without touching its address. The usual review of one is a diff of two Solidity files, which answers a different question: it shows what the source changed, not what a caller will find at the proxy afterwards. `upgradediff` reads both implementations off the chain, takes the four byte constants each dispatcher compares a call against, and reports the function surface that disappears. Removed functions are what break integrations, and a proxy still pointing at the old code is what makes an "upgrade" a no-op.

## Use

```sh
upgradediff --rpc $RPC --old 0xaaa --new 0xbbb
upgradediff --rpc $RPC --proxy 0xppp --old 0xaaa --new 0xbbb
upgradediff --rpc $RPC --old 0xaaa --new 0xbbb --allow-removed 0x2e1a7d4d
upgradediff --rpc $RPC --old 0xaaa --new 0xbbb --json
```

Exit code `0` when the upgrade is safe to run, `1` when it is not, `2` when the comparison could not be made. The same three codes as the rest of the family, so it drops into a deploy pipeline as a gate.

## What it reads

| Read | Why |
| --- | --- |
| `eth_getCode` of both implementations | the function surface of each, from the dispatcher's four byte comparisons |
| the EIP-1967 implementation slot of the proxy | which implementation the proxy will actually delegate to |
| code size of both | a large change in size is a hint that the diff is bigger than the ABI suggests |

The metadata suffix is cut before the scan. Solidity appends a CBOR map whose bytes are not instructions, and reading it as code invents selectors that do not exist.

## A real run

Two implementations and a proxy on anvil. `VaultV2` removes `withdraw(uint256)` and adds `sweep(address)`. The proxy still points at `VaultV1`:

```
$ upgradediff --rpc $RPC --proxy $PROXY --old $V1 --new $V2
old  0x5fbdb2315678afecb367f032d93f642f64180aa3  1333 bytes  5 selectors
new  0xe7f1725e7734ce288f8367e1bb143e90bb3f0512  866 bytes  5 selectors

removed from the function surface (1)
  0x2e1a7d4d  callers of this will revert
added to the function surface (1)
  0x01681a62
unchanged (4)
code size 1333 -> 866 (-467 bytes)

proxy 0x9fe46736679d2d9a65f0992f2272de9f3c7fa6e0 points at 0x5fbdb2315678afecb367f032d93f642f64180aa3
that is not the new implementation, so this upgrade has not landed

not safe to run: 1 selector(s) disappear, the proxy does not point at the new implementation
```

Two separate reasons, both reported: a function that callers use is gone, and the upgrade has not actually landed.

Allow the removal, because it was decided on purpose, and the proxy is still the blocker:

```
$ upgradediff --rpc $RPC --proxy $PROXY --old $V1 --new $V2 --allow-removed 0x2e1a7d4d
not safe to run: the proxy does not point at the new implementation
```

After `upgradeTo(V2)` on the proxy:

```
$ upgradediff --rpc $RPC --proxy $PROXY --old $V1 --new $V2 --allow-removed 0x2e1a7d4d
old  0x5fbdb2315678afecb367f032d93f642f64180aa3  1333 bytes  5 selectors
new  0xe7f1725e7734ce288f8367e1bb143e90bb3f0512  866 bytes  5 selectors

removed from the function surface (1)
  0x2e1a7d4d  allowed
added to the function surface (1)
  0x01681a62
unchanged (4)
code size 1333 -> 866 (-467 bytes)

proxy 0x9fe46736679d2d9a65f0992f2272de9f3c7fa6e0 points at 0xe7f1725e7734ce288f8367e1bb143e90bb3f0512
that is the new implementation

upgrade is in place: the proxy points at the new code and no selector a caller depends on disappeared (1 removal(s) allowed on purpose)
```

`0x2e1a7d4d` is `withdraw(uint256)` and `0x01681a62` is `sweep(address)`, both taken from the deployed code rather than from a list someone typed.

## What it does not do

- **It reads the dispatcher, not the ABI.** A selector is found when the code compares a call against a four byte constant. A function reached only through a fallback, a diamond facet added at runtime, or an assembly dispatcher that does not compare constants will not appear. The tool says when it found no selectors at all rather than reporting a clean diff.
- **A removed selector is not proof of a bug.** It is proof that a caller of that function will revert after the upgrade. Whether that is acceptable is the decision the `--allow-removed` list records.
- **Storage layout is not compared.** Two implementations can keep every selector and still corrupt storage. Use `storagediff` on the two build artefacts for that, or read the layout of the deployed code with a state diff.
- **Initialiser state is not checked.** Whether an implementation is already initialised is `proxycheck`'s question.
- **A proxy with no implementation slot** is reported as not pointing at the new code, which is correct but may mean the proxy uses a different slot. This tool only reads EIP-1967.

## Tests

27 unit tests with no network: the selector scan on hand written dispatchers, metadata that must not be read as code, a removal that blocks, a removal that is allowed, an addition that does not block, a proxy pointing at the new code, at the old code and at nothing, and the three exit codes.

CI runs those on Python 3.9, 3.10 and 3.12, and adds a job against a real chain: deploy two implementations and a proxy on anvil, require exit `1` while the proxy points at the old one, require exit `1` for the unallowed removal, upgrade the proxy, and require exit `0`.
