# Public Testnet Run — Horizon Agent Trader

The full demo flow executed on the **public HSK Chain testnet** (not a fork), 25 Nov 2026
±23:15–23:19 WIB (16:15–16:19 UTC). Every transaction below is live on the public explorer.

- Network: HSK Chain testnet, chainId **133**
- RPC: `https://testnet.hsk.xyz`
- Explorer: https://testnet-explorer.hskchain.net
- Pool (HSKSwap USDT/WHSK 0.05%): `0xff2b7E501C870980Bf5641B4a70D0F9fb0f6f6ab`
- Deployer / owner: `0xF581F7BFe1B68E93C56F0f23cF2De480EbA8925D`
- Agent: `0x366adD307862af56b4149D7A6eac812485daD885`
- **AgentVault (public testnet): `0xFcCB5561732d12F054c09CbB4d4fF5D42054A3eB`**
  https://testnet-explorer.hskchain.net/address/0xFcCB5561732d12F054c09CbB4d4fF5D42054A3eB

## Faucet funding — actual drip was 0.1 HSK, not 1 HSK

BOS claimed the official faucet (https://faucet.hskchain.net) for both project wallets.
The faucet actually dispensed **0.1 HSK per address** (the replay script's header assumed
1 HSK). Both claims confirmed on-chain:

| Wallet | Faucet tx | Amount |
|---|---|---|
| deployer | [0x280fbe0a…c34be9a2](https://testnet-explorer.hskchain.net/tx/0x280fbe0aa909a8426f2646a9135ea27619a9cf0c19840c5d9d351f19c34be9a2) | 0.1 HSK |
| agent | [0x712633e0…aab0ae97d](https://testnet-explorer.hskchain.net/tx/0x712633e0346e2e265c3ad62d2b2503d85c024ccfd97fbb1d08833b7aab0ae97d) | 0.1 HSK |

Because of that, the demo ran with the **same flow and the same `agent.py` commands** as
`scripts/run_public_demo.sh`, at reduced amounts (~1/10 scale: threshold 2 bps instead of
15 bps, trade size 0.1 USDT instead of 0.5 USDT). Testnet HSK is worthless and gas is
~1 gwei, so the smaller budget changed nothing about what was proven.

## Step-by-step transactions

### 1. Deployer acquires USDT and deploys the vault

| Step | Tx | Result |
|---|---|---|
| Wrap 0.09 HSK → WHSK | [0xad2490d4…74ff6a10720f](https://testnet-explorer.hskchain.net/tx/0xad2490d47adc90fb00e510ac9aa9be09aeca97e13b8f627d5caf74ff6a10720f) | OK, gas 51,856 |
| Approve WHSK for router | [0xc5c800ed…6bb6727a](https://testnet-explorer.hskchain.net/tx/0xc5c800ed366f2dfdd1beb8a99969a4ca6c27dac87ae41a6dc26e57096bb6727a) | OK |
| Swap 0.04 WHSK → USDT | [0xb6f4509a…6c6de9](https://testnet-explorer.hskchain.net/tx/0xb6f4509a2aec5c038c6d80de560648a8a080f39eeb65ec827265c1ff426c6de9) | OK, ~3.13 USDT received |
| **Deploy AgentVault** | [0xb99c8978…6861a9](https://testnet-explorer.hskchain.net/tx/0xb99c8978d3ba87e220c3beca6d8cb68c506fb26292e5268b3088f8f3836861a9) | **`0xFcCB5561732d12F054c09CbB4d4fF5D42054A3eB`**, gas 2,336,218 (identical to the fork measurement) |

### 2. Fund + configure the vault

| Step | Tx | Result |
|---|---|---|
| Widen pool observation cardinality | [0xd14a718c…310e0f](https://testnet-explorer.hskchain.net/tx/0xd14a718c2af93b4934f31c61a1fb4e523dd18c4beb4a682d799ca54bee310e0f) | OK |
| Approve + deposit 2 USDT | [approve](https://testnet-explorer.hskchain.net/tx/0xf2cc6862f61d08d4746675eb65f6c9dfd1cd1e23feb2bbbfa828cfc050f0906c) · [deposit](https://testnet-explorer.hskchain.net/tx/0x8af4f2b5d0882c27c4c0b51b074a1f2525d9a2c2974693f464000b7f1c56127c) | OK |
| Approve + deposit 0.03 WHSK | [approve](https://testnet-explorer.hskchain.net/tx/0xe8cafacccbcb4d35a044ec570b3f101fe33103d268593b6b9d602d996ecd47a3) · [deposit](https://testnet-explorer.hskchain.net/tx/0xbf8d190d1f51abcd8e76bee7183a3f5c52f19ce1692eef09583fac51c8e26572) | OK |
| Snapshot initial equity | [0xe4fcf37c…35e2b4fa](https://testnet-explorer.hskchain.net/tx/0xe4fcf37c046a149a84733853fb30b8f18549935ca1b116e989a086eb35e2b4fa) | Equity snapshot 4.346249 USDT |
| Set strategy (threshold 2 bps, size 0.1 USDT, cap 2 USDT, TWAP 60 s, cooldown 15 s, slippage 50 bps, stop-loss 1000 bps) | [0x29f1ea4b…1a2618e](https://testnet-explorer.hskchain.net/tx/0x29f1ea4bb8a0d23177326c37779570aacd92581ebd9de7105fb3a136a1a2618e) | OK |

### 3. Agent stages a dislocation, vault trades against it

| Step | Tx | Result |
|---|---|---|
| Agent wraps 0.09 HSK → WHSK | [0x62a26e12…33da4](https://testnet-explorer.hskchain.net/tx/0x62a26e127bdb87d7ceaf72cae13e9e2418eb65e86ef6932fc9a6b8adffc33da4) | OK |
| Agent approves + sells 0.088 WHSK → USDT (staging) | [approve](https://testnet-explorer.hskchain.net/tx/0x156bd391cedd2d620d90f4d46af87b604fb0f1d946a57d3e7761a1497d66e659) · [swap](https://testnet-explorer.hskchain.net/tx/0x1b67ac9c6c70b458766c95b2631c5da6f04c9c766074b74b6ef79e35146dfffa) | 6.877662 USDT received; spot tick moved away from TWAP |
| **`executeTrade()` — vault BUY** | [0xb1f9ac65…bfd26e9c](https://testnet-explorer.hskchain.net/tx/0xb1f9ac6527cf1b46eab6df840dbdaf7ba7cbc259ed80e5cfeb2d9431bfd26e9c) | **BUY 0.1 USDT → 0.001278 WHSK**, on-chain deviation 2 bps, gas 291,606 |

Agent log at detection: `deviation 3 bps >= 2 -> SIGNAL BUY WHSK (cheap) -> executeTrade()`,
followed by the vault's `TradeExecuted` event (buy, in 0.1 USDT, out 0.001278 WHSK,
deviation 2 bps, equity after 4.345374 USDT).

## Final state after the run

- Vault positions: **1.900000 USDT + 0.031278 WHSK**, equity **4.345374 USDT**, total trades **1**
- Deployer: 0.006483 HSK · 0.02 WHSK · 1.127022 USDT
- Agent: 0.009382 HSK · 0.002 WHSK · 6.877662 USDT

## Honesty notes

- The dislocation was staged by the project's own agent wallet (a disclosed test
  technique — the same one used in the fork demo), because the public testnet pool is
  otherwise idle. The vault's signal check, TWAP anchoring, and rule gates all ran
  on-chain exactly as they would against an organic dislocation.
- Amounts are small because the faucet's real drip (0.1 HSK) is 1/10 of what the replay
  script assumed; the contract, the pool, and every rule are the production code path.
