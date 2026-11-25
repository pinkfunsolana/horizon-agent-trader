# Demo video script — Horizon Agent Trader (target ≤ 3:00)

Format: screen recording of the terminal + testnet explorer tabs. English voiceover or captions.
Scenes 3–5 use the recorded fork run (identical code path); if the public-testnet replay has been
run by recording day, prefer its real explorer links and say "live on HSK Chain testnet".

| # | Time | Screen | Narration (EN) |
|---|---|---|---|
| 1 | 0:00–0:20 | Title card + DoraHacks hackathon page | "Horizon Agent Trader — an AI trading agent for HSKSwap on HSK Chain, built for the HSK Chain Horizon Hackathon, Track 1: AI Agent Trading." |
| 2 | 0:20–0:50 | `AgentVault.sol` scrolled to the rules table / README diagram | "Every trading bot claims risk controls. Ours are not in the bot — they are in the vault contract that holds the money. Threshold, position size, daily caps, cooldown, slippage priced off TWAP, and a hard stop-loss. The agent can only ask; the contract decides." |
| 3 | 0:50–1:20 | Terminal: `agent.py status` | "The vault is funded with USDT and WHSK. Here are live positions, equity, PnL against the snapshot, and every risk parameter — readable by anyone, on-chain." |
| 4 | 1:20–1:50 | Terminal: staging swap, then `agent.py run` → TRADE EXECUTED | "We push the thin testnet pool off its TWAP — disclosed staging, the same thing every testnet team must do. The agent spots a 600-plus bps dislocation, and the vault buys the dip, sized by contract, filled against a TWAP-anchored minimum. Watch the deviation decay: 640, 151, 2 bps. That's mean reversion doing its job." |
| 5 | 1:50–2:20 | Terminal: opposite staging → SELL execution; explorer tx page | "Push the price the other way and the vault sells into strength — receiving 5.09 USDT for a 5 USDT TWAP notional. The spread capture is the strategy's edge, settled on-chain." |
| 6 | 2:20–2:45 | Terminal: revert montage — `cooldown`, `paused`, `no signal` | "And when the agent asks at the wrong time? Cooldown: reverted. Paused by the owner: reverted. No signal: reverted. The bot cannot break the rules — it doesn't hold them." |
| 7 | 2:45–3:00 | `agent.py chat` — `set risk low`, `status`; closing card with repo + addresses | "Risk appetite is a conversation: 'set risk low' rewrites the strategy on-chain. Horizon Agent Trader — autonomous trading, with the discipline enforced where the money lives. Code and full demo log are in the repo." |

Production notes:
- Keep terminal font large; highlight the `TRADE EXECUTED` lines and the three revert messages.
- Show the testnet explorer for at least one trade tx (public replay) or the fork log + DEMO-LOG.md.
- Do not claim mainnet profitability; testnet prices are arbitrary and staging is disclosed.
