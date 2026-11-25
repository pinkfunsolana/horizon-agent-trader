#!/usr/bin/env bash
# =============================================================================
# Horizon Agent Trader — PUBLIC TESTNET demo replay (HSK Chain testnet, 133)
#
# Prerequisite (one human minute, cannot be automated — the official faucet is
# protected by reCAPTCHA): claim 1 testnet HSK for EACH project wallet at
# https://faucet.hskchain.net/faucet
#   deployer: see ../keys.txt  (0xF581...)
#   agent:    see ../keys.txt  (0x366a...)
# Amounts below are sized for that 1 HSK-per-wallet budget. Testnet HSK is
# worthless; gas on testnet is ~1 gwei so fees are negligible.
#
# What it does: wrap -> acquire USDT -> deploy AgentVault -> fund + configure ->
# stage a price dislocation from the agent wallet -> wait for the TWAP lag ->
# the agent detects the signal and the vault executes a mean-reversion BUY.
# Every transaction prints its testnet explorer link.
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")/../agent"
export HSK_RPC="${HSK_RPC:-https://testnet.hsk.xyz}"
PY="${PY:-../../../.venv/bin/python}"

echo "== balances (must show >= ~0.9 HSK on deployer and agent) =="
$PY agent.py balances

echo "== deployer: wrap 0.90 HSK, swap 0.30 WHSK -> USDT (~22 USDT) =="
$PY agent.py wrap --from deployer --amount 0.90
$PY agent.py swap --from deployer --in WHSK --amount 0.30

echo "== deploy vault =="
$PY agent.py deploy-vault

echo "== fund vault (15 USDT + 0.25 WHSK) and set faucet-scale strategy =="
# threshold 15 bps / TWAP 60 s: sized so a ~0.85 WHSK staging sell (which moves
# this thin test pool ~30-35 bps) still clears the trigger after TWAP lag.
$PY agent.py setup-vault --usdt 15 --whsk 0.25 \
  --threshold 15 --size 0.5 --cap 20 --max-trades 10 \
  --stoploss 1000 --slippage 30 --twap 60 --cooldown 15

$PY agent.py status

echo "== agent: wrap 0.90 HSK and stage a dislocation (sell 0.85 WHSK) =="
$PY agent.py wrap --from agent --amount 0.90
$PY agent.py swap --from agent --in WHSK --amount 0.85

echo "== wait 20 s so spot separates from the 60 s TWAP =="
sleep 20

echo "== agent run: expect SIGNAL + BUY execution by the vault =="
$PY agent.py run --poll 10 --max-polls 12 --once

$PY agent.py status
echo "DONE. Save the explorer links above for the DoraHacks BUIDL page."
