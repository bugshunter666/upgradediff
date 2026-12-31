# upgradediff

What an upgrade changes, read from the deployed bytecode: which functions stop existing, which appear, and whether the proxy actually points at the new code.

```
pipx install upgradediff
```

## Example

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

MIT. Source and issues: https://github.com/bugshunter666/upgradediff
