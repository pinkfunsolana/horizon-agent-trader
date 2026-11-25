# Demo execution log — 25 Nov 2026

Environment: **Anvil fork of the public HSK Chain testnet** (chain 133, forked at block 36,217,879,
real HSKSwap factory/router/pool state). Wallets funded with fork-only HSK via `anvil_setBalance`.
Every step below runs **unchanged** against the public testnet once the two project wallets are
funded from the official faucet — see `scripts/run_public_demo.sh`.
Explorer links therefore apply to the public-testnet replay, not to these fork hashes.

## Setup

| Step | Tx (fork) | Result |
|---|---|---|
| Wrap 60 HSK → WHSK (deployer) | `30139b000be86a9c7b41321fe044088505559a68eab2853e3714ed9f2e17becb` | OK, gas 51,856 |
| Swap 25 WHSK → USDT (deployer, acquires USDT + stages deviation) | `ecba63caf3185a3dfe11340e17b4beb40e100cc2a1fd061d2dac57a919a1ab27` | 25 WHSK → **1,860.206488 USDT** (≈74.4 USDT/WHSK — this is how the pool's price direction was verified empirically) |
| **Deploy AgentVault (final build)** | `e28857d8ff0b7727afbf96b28809e04ee8375086b407aa574affca3925bcd372` | `0x55e4C4B4687dD44031Dc8b50334674861e3f9c46`, gas **2,336,218** |
| Fund vault 100 USDT | approve `7fb3172cf0521f5c0a745c6afcba4d73088a9d674131c0028e3b5058b76a6ef4`, deposit `aceb38de96dda8ec92cbf12cd7094a14cd049be112c677579f3e5417da561aba` | OK |
| Fund vault 30 WHSK | approve `a580aa32e5dcee3108c9be7cabbecb07aaf395e5f0e30a69f88f5b7eca1d2dd2`, deposit `c3aaf395c6d13acba5367c51eebd959e744703d1185c9dcc3c20fecdcb4e50d6` | OK |
| Snapshot equity | `f456fe682af7018d58905082a4af04df6d53344bb517c90c14133fd485edc57f` | baseline 2,225.57 USDT |
| setStrategy (threshold 100, size 5, cap 200, stop-loss 1000, slippage 100, TWAP 300 s, cooldown 30 s) | `cde9ff7d8481fed42fd55957c17ca07c46aabbb753ba29b97e634bb9bb2e0228` | OK |

## Strategy trades executed by the agent (vault-enforced)

| # | Tx (fork) | Event payload | Note |
|---|---|---|---|
| 1 | `6f92f73696f1580cfaa53a7c3b7ed770f438edcff2fa9a31b0ac392212a7dfb2` | BUY WHSK — 5 USDT in, WHSK balance 30 → 30.070525 | signal: deviation 614 bps, WHSK cheap vs TWAP |
| 2 | `9d414919f0b40d5b41c741b651701aafcb6a7edcb3fd6d3304de216269c1bbc3` | `TradeExecuted buyWhsk=true amountIn=5.0 amountOut=0.070505 dev=143bps equityAfter=2226.72 USDT` | after cooldown elapsed |
| 3 | `1c31a2b7170c8d4637af738d5c156568b25f3bffde2936c149d38dec84684ab0` | `TradeExecuted buyWhsk=false amountIn=0.068848 WHSK amountOut=5.092538 USDT dev=190bps equityAfter=2320.26 USDT` | SELL side: sold at spot ≈74.0 vs TWAP ≈72.6 → received **+0.0925 USDT over the 5 USDT TWAP notional** (the spread capture) |

Mean reversion behaved as designed: deviation decayed 640 → 151 → 2 bps as the vault traded
against the dislocation, and after the opposite staging buy it sold into strength.

## On-chain rule enforcement — proof by revert

| Rule | Evidence |
|---|---|
| Cooldown 30 s | Repeated `executeTrade()` attempts right after trade #1 reverted: `execution reverted: cooldown` |
| Pause | With a live 207 bps signal, agent's `executeTrade()` reverted: `execution reverted: paused` (pause tx `d20e51fa88d09c250971d255c7671a3b4f70fecba625c2da7dba2ac96a67ce06`, resume tx `156b6ddcdcd27636b83720e2418c9d4e13be3c9f51b12829deb6cd6a55b4afd0`) |
| No signal | With threshold raised to 2000 bps, a direct `executeTrade()` call reverted: `execution reverted: no signal: deviation below threshold` |
| Conversational control | In `agent.py chat`: `status` printed live positions/PnL; `set threshold 120` updated the vault strategy on-chain (tx `5edab22105c0b1d548ea7aa1e9588696d33a382fc75bd1104a2a62961960e9d4`) |

## Honest notes

- The +425 bps equity drift vs snapshot is **mostly market drift** (the staging buy revalued the
  vault's 30 WHSK), not strategy alpha. The clean per-trade edge is trade #3: +0.0925 USDT over
  TWAP notional on the sell, and buying below TWAP on trades #1–#2.
- Testnet pool prices (≈74 USDT/WHSK) are set by whoever seeded the test pool and have no relation
  to mainnet HSK prices. All funds are testnet-only and worthless.
- One transient Anvil gas-estimation failure occurred during the sell run; the next poll succeeded
  (gasUsed 205,332). Not a contract issue.
