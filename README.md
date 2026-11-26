<p align="center">
  <img src="assets/logo.webp" alt="Horizon Agent Trader" width="240">
</p>

# Horizon Agent Trader

**An AI trading agent for HSKSwap whose risk rules live on-chain, in the vault — not in the bot.**

Built for the **HSK Chain Horizon Hackathon · Seoul (DoraHacks)** — **Track 1: AI Agent Trading**.
Chain: **HSK Chain** (HashKey Chain), EVM L2. Built and proven on **HSK Chain testnet (chain 133)**;
mainnet deployment (chain 177) is a single command once mainnet gas is funded (see *Mainnet*).

---

## The problem with trading bots

Every hackathon trading bot says "strict risk controls and stop-loss rules" — and then enforces
them in the bot's own code, where a bug, a prompt injection, or a compromised key can silently
remove them. The money has no protection of its own.

## What we built

Two components with a hard trust boundary between them:

### 1. `AgentVault` — the on-chain strategy vault (`src/AgentVault.sol`)

A smart contract that **holds the funds** (USDT + WHSK) and is the only entity that can trade.
It exposes exactly one trading entry point, `executeTrade()`, callable only by the authorized
agent address — and it evaluates **every rule itself, on-chain, before any swap**:

| Rule | Enforcement |
|---|---|
| Signal | Spot tick vs **on-chain TWAP** (`pool.observe()`) deviation must exceed `thresholdBps` |
| Direction | Mean reversion only: buy WHSK when it trades cheap vs TWAP, sell when rich |
| Position size | Fixed notional per trade (`tradeSizeUsdt`) — the agent cannot choose a size |
| Daily limits | `maxTradesPerDay` and `dailyCapUsdt`, reset by block-timestamp day |
| Frequency | `cooldownSec` minimum between trades |
| Slippage | Min-out is priced off the **TWAP price** (± `slippageBps`), never off spot |
| Stop-loss | Before every trade, equity is marked to spot; a drawdown ≥ `stopLossBps` vs the equity snapshot **halts the vault permanently** until the owner reviews it |
| Kill switch | Owner can `pause()` at any time; owner alone sets strategy, agent, deposits, withdrawals |

The agent literally cannot overspend, overtrade, trade without a signal, or trade through a
stop-loss — the contract reverts. We proved each gate by triggering its revert (see *Demo log*).

### 2. The agent client (`agent/agent.py`)

A Python agent that monitors the HSKSwap **USDT/WHSK 0.05% pool**, computes the same spot-vs-TWAP
deviation the vault will check, logs every decision (`no trade` / `SIGNAL` / vault response), and
calls `executeTrade()` when the signal fires. It also provides the track's required
**conversational interface**:

```
$ python agent.py chat
you> status          → live pool state, vault positions, equity, PnL, all risk params
you> set threshold 120
you> set size 0.03
you> set risk low|medium|high   → preset threshold+size bundles, applied on-chain
you> run             → monitor & execute
you> pause / resume
```

## Strategy (documented, deliberately simple)

Mean reversion against the pool's own TWAP:

- If spot tick deviates from the TWAP tick by ≥ threshold (≈1 bp per tick), trade **against** the
  dislocation: buy the cheap side, sell the rich side, sized at the fixed notional.
- Min-out anchored to TWAP means the vault only fills at prices that capture the dislocation
  minus the slippage allowance — it cannot chase.
- On the shallow testnet pool this visibly walks the price back to fair value (in our run the
  deviation decayed 640 → 151 → 2 bps across two buys, and the sell leg received **5.0925 USDT
  for a 5 USDT TWAP notional** — the spread capture, on-chain).

## Verified deployment targets (HSKSwap = Uniswap V3 fork)

| | Testnet (133) | Mainnet (177) |
|---|---|---|
| RPC | `https://testnet.hsk.xyz` | `https://mainnet.hsk.xyz` |
| Factory | `0x2dC2c21D1049F786C535bF9d45F999dB5474f3A0` | `0x972cA9D1662F5e029cD18327D29026532E84c742` |
| SwapRouter02 | `0xa6914E66690c6794244B5f66a09eAEbf66254237` | `0x2c16f75b95Cf1390c328aB70e2CEE7f4b80bD8F3` |
| Pool | USDT/WHSK 0.05%: `0xff2b7E501C870980Bf5641B4a70D0F9fb0f6f6ab` | — |

Testnet addresses were verified on-chain (`pool.factory()`, `router.factory()`, `router.WETH9()`,
live `slot0`/`observe` reads and real swaps) on 2026-11-25 — not copied from docs.
Testnet USDT is a fixed-supply mock (no public mint): the flow acquires USDT by swapping WHSK,
exactly as the demo does. Testnet pool prices (~74 USDT/WHSK) are arbitrary test values.

## Demo evidence

The full flow was executed end-to-end **twice**:

1. On an **Anvil fork of the public testnet** (identical code, identical pool state, fork-funded
   wallets) — 3 strategy trades (2 BUY, 1 SELL), plus revert proofs for the cooldown, pause, and
   no-signal gates. Full tx-by-tx log: **`deployments/DEMO-LOG.md`**.
2. On the **public testnet itself** (25 Nov 2026) — vault deployed, funded, and the agent staged
   a dislocation that the vault traded against with a real on-chain BUY. Full tx-by-tx log with
   explorer links: **`deployments/PUBLIC-RUN.md`**.

**Public testnet deployment (chain 133):**

| | |
|---|---|
| AgentVault | `0xFcCB5561732d12F054c09CbB4d4fF5D42054A3eB` |
| Deployer / owner | `0xF581F7BFe1B68E93C56F0f23cF2De480EbA8925D` |
| Agent | `0x366adD307862af56b4149D7A6eac812485daD885` |
| Explorer | https://testnet-explorer.hskchain.net/address/0xFcCB5561732d12F054c09CbB4d4fF5D42054A3eB |

To replay on the **public testnet** (identical commands, real explorer links), the only manual
step is claiming the official faucet (reCAPTCHA-protected; observed drip 0.1 HSK/address on
2026-11-25, so the replay amounts in the script may need scaling to the actual balance) for the
two project wallets, then:

```bash
bash scripts/run_public_demo.sh
```

## Run it yourself

```bash
# prerequisites: Foundry (forge), Python 3.12 + web3 (venv), project keys in ../keys.txt
forge build
cd agent
export HSK_RPC=https://testnet.hsk.xyz        # or http://127.0.0.1:8545 for a local fork
python agent.py balances
python agent.py deploy-vault
python agent.py setup-vault --usdt 15 --whsk 0.25 --threshold 15 --size 0.5 --cap 20 --twap 60 --cooldown 15
python agent.py status
python agent.py run --poll 10 --max-polls 12 --once
python agent.py chat
```

Local fork used for the recorded demo:

```bash
anvil --fork-url https://testnet.hsk.xyz --chain-id 133 --port 8545 --block-time 2
# then anvil_setBalance for the two wallets, and the same agent.py commands with HSK_RPC=http://127.0.0.1:8545
```

## Mainnet

Hackathon rules require a mainnet deployment for demo eligibility / prize claim. Measured costs
(mainnet base fee 500 gwei and HSK ≈ $0.0806, both read live on 2026-11-25):

- Deploy `AgentVault`: 2,336,218 gas → **≈1.17 HSK ≈ $0.09**
- Each `executeTrade`: ~205–295k gas → ≈0.10–0.15 HSK ≈ **$0.01**
- Whole demo package (deploy + ~15 tx): **≤ 2 HSK ≈ $0.17**

No official mainnet faucet or gas-sponsorship program exists (checked: DoraHacks page + official
docs, 2026-11-25), so mainnet HSK must be bought on an exchange and withdrawn/bridged — a funding
decision intentionally left to the project owner. The agent takes all addresses from constants at
the top of `agent.py`; switching networks is an RPC + address swap, no code changes.

## Project layout

```
src/AgentVault.sol      the vault (strategy + risk engine)
src/TickMath.sol        vendored Uniswap V3 TickMath (GPL-2.0-or-later, attributed)
agent/agent.py          agent client + conversational interface
scripts/run_public_demo.sh   one-command public-testnet replay
deployments/            fork demo log (DEMO-LOG.md) + public testnet run (PUBLIC-RUN.md)
```

## AI-use disclosure

This project was designed and implemented with the help of an AI coding agent (Muse), including
contract code, the client, tests-by-execution, and this documentation. All claims in this README
were verified by actually running the system; the demo log distinguishes measured results from
estimates, and testnet staging (creating the price dislocation the agent then trades against) is
disclosed rather than hidden.

## License

MIT for original code. `src/TickMath.sol` is vendored from Uniswap V3 core under GPL-2.0-or-later.
