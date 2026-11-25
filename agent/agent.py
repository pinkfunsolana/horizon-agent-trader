#!/usr/bin/env python3
"""
Horizon Agent Trader — off-chain AI agent client for the AgentVault on HSK Chain (HSKSwap).

Track: HSK Chain Horizon Hackathon · Seoul — Track 1 "AI Agent Trading".

The agent monitors the HSKSwap USDT/WHSK pool, compares spot vs on-chain TWAP, and asks the
AgentVault to execute a mean-reversion trade when the vault's own on-chain rules allow it.
ALL risk limits live in the vault contract; this client can only trigger, never override.

Usage (from project/agent/):
    python agent.py status                 # dashboard: prices, positions, PnL, params
    python agent.py wrap   --from agent --amount 0.9
    python agent.py swap   --from agent --in WHSK --amount 0.4        # acquire USDT / stage
    python agent.py deploy-vault
    python agent.py setup-vault --usdt 0.20 --whsk 20 --threshold 100 --size 0.05
    python agent.py run --poll 10 --max-polls 30                      # monitor + auto-execute
    python agent.py set --threshold 80 --size 0.03                    # owner strategy update
    python agent.py chat                                              # conversational interface

Network: HSK_RPC env var (default: public testnet https://testnet.hsk.xyz).
         For the local Anvil fork demo use HSK_RPC=http://127.0.0.1:8545.
Keys: read from ../../keys.txt (project testnet keys, mode 600). Never mainnet keys.
"""

import argparse
import json
import os
import sys
import time
from decimal import Decimal

from web3 import Web3
from web3.exceptions import ContractLogicError
from web3.logs import DISCARD

# ----------------------------------------------------------------------------- config
HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
WORKSPACE = os.path.dirname(PROJECT)
KEYS_FILE = os.path.join(WORKSPACE, "keys.txt")
DEPLOYMENT_FILE = os.path.join(PROJECT, "deployment.json")
VAULT_ARTIFACT = os.path.join(PROJECT, "out", "AgentVault.sol", "AgentVault.json")

RPC_URL = os.environ.get("HSK_RPC", "https://testnet.hsk.xyz")
EXPLORER = "https://testnet-explorer.hskchain.net"

# HSKSwap on HSK Chain TESTNET (chain 133) — verified on-chain 2026-11-25 (see ../ATURAN notes in README)
FACTORY = "0x2dC2c21D1049F786C535bF9d45F999dB5474f3A0"
ROUTER = "0xa6914E66690c6794244B5f66a09eAEbf66254237"
POOL = "0xff2b7E501C870980Bf5641B4a70D0F9fb0f6f6ab"
USDT = "0x98b6173A8b7DFc52CE8bc88F1184A918A1CCaa4F"
WHSK = "0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6"
POOL_FEE = 500

ERC20_ABI = json.loads("""[
 {"type":"function","name":"balanceOf","stateMutability":"view","inputs":[{"name":"a","type":"address"}],"outputs":[{"type":"uint256"}]},
 {"type":"function","name":"approve","stateMutability":"nonpayable","inputs":[{"name":"s","type":"address"},{"name":"v","type":"uint256"}],"outputs":[{"type":"bool"}]},
 {"type":"function","name":"transfer","stateMutability":"nonpayable","inputs":[{"name":"t","type":"address"},{"name":"v","type":"uint256"}],"outputs":[{"type":"bool"}]},
 {"type":"function","name":"symbol","stateMutability":"view","inputs":[],"outputs":[{"type":"string"}]},
 {"type":"function","name":"decimals","stateMutability":"view","inputs":[],"outputs":[{"type":"uint8"}]}
]""")

WHSK_ABI = ERC20_ABI + json.loads("""[
 {"type":"function","name":"deposit","stateMutability":"payable","inputs":[],"outputs":[]},
 {"type":"function","name":"withdraw","stateMutability":"nonpayable","inputs":[{"name":"v","type":"uint256"}],"outputs":[]}
]""")

ROUTER_ABI = json.loads("""[
 {"type":"function","name":"exactInputSingle","stateMutability":"payable",
  "inputs":[{"name":"params","type":"tuple","components":[
    {"name":"tokenIn","type":"address"},{"name":"tokenOut","type":"address"},
    {"name":"fee","type":"uint24"},{"name":"recipient","type":"address"},
    {"name":"amountIn","type":"uint256"},{"name":"amountOutMinimum","type":"uint256"},
    {"name":"sqrtPriceLimitX96","type":"uint160"}]}],
  "outputs":[{"type":"uint256"}]}
]""")

POOL_ABI = json.loads("""[
 {"type":"function","name":"slot0","stateMutability":"view","inputs":[],"outputs":[
   {"name":"sqrtPriceX96","type":"uint160"},{"name":"tick","type":"int24"},
   {"name":"observationIndex","type":"uint16"},{"name":"observationCardinality","type":"uint16"},
   {"name":"observationCardinalityNext","type":"uint16"},{"name":"feeProtocol","type":"uint32"},
   {"name":"unlocked","type":"bool"}]},
 {"type":"function","name":"observe","stateMutability":"view","inputs":[{"name":"secondsAgos","type":"uint32[]"}],
  "outputs":[{"name":"tickCumulatives","type":"int56[]"},{"name":"secondsPerLiquidityCumulativeX128s","type":"uint160[]"}]},
 {"type":"function","name":"increaseObservationCardinalityNext","stateMutability":"nonpayable",
  "inputs":[{"name":"n","type":"uint16"}],"outputs":[]},
 {"type":"function","name":"liquidity","stateMutability":"view","inputs":[],"outputs":[{"type":"uint128"}]}
]""")


def load_keys():
    keys = {}
    role = None
    with open(KEYS_FILE) as f:
        for line in f:
            line = line.strip()
            if line.startswith("##"):
                role = line.lstrip("# ").strip()
                keys[role] = {}
            elif role and line.startswith("address:"):
                keys[role]["address"] = line.split(":", 1)[1].strip()
            elif role and line.startswith("private_key:"):
                keys[role]["pk"] = line.split(":", 1)[1].strip()
    return keys


KEYS = load_keys()
w3 = Web3(Web3.HTTPProvider(RPC_URL, request_kwargs={"timeout": 30}))
ACCOUNTS = {role: w3.eth.account.from_key(v["pk"]) for role, v in KEYS.items()}


def vault_contract():
    with open(VAULT_ARTIFACT) as f:
        artifact = json.load(f)
    with open(DEPLOYMENT_FILE) as f:
        dep = json.load(f)
    return w3.eth.contract(address=Web3.to_checksum_address(dep["vault"]), abi=artifact["abi"]), dep


def erc20(addr, abi=ERC20_ABI):
    return w3.eth.contract(address=Web3.to_checksum_address(addr), abi=abi)


def send_tx(acct, fn, value=0):
    """Build, sign, send a contract call; print hash + explorer link; return receipt."""
    tx = fn.build_transaction(
        {
            "from": acct.address,
            "nonce": w3.eth.get_transaction_count(acct.address, "pending"),
            "value": value,
            "chainId": w3.eth.chain_id,
            "gasPrice": int(w3.eth.gas_price * 1.2) + 1,
        }
    )
    tx["gas"] = int(w3.eth.estimate_gas(tx) * 1.3) + 21000
    signed = acct.sign_transaction(tx)
    h = w3.eth.send_raw_transaction(signed.raw_transaction)
    rcpt = w3.eth.wait_for_transaction_receipt(h, timeout=180)
    link = f"{EXPLORER}/tx/{h.hex()}" if "127.0.0.1" not in RPC_URL else "(local fork tx)"
    print(f"    tx {h.hex()}  status={rcpt.status} gasUsed={rcpt.gasUsed}  {link}")
    if rcpt.status != 1:
        raise RuntimeError(f"transaction reverted: {h.hex()}")
    return rcpt


def fmt(wei, dp=6):
    return f"{Decimal(wei) / Decimal(10**18):.{dp}f}"


def price_from_sqrt(sqrt_x96):
    # (sqrt/2^96)^2 is WHSK-per-USDT for this pool; invert for USDT-per-WHSK.
    return (Decimal(2) ** 192) / (Decimal(sqrt_x96) ** 2)


def pool_state(window=300):
    pool = erc20(POOL, POOL_ABI)
    slot0 = pool.functions.slot0().call()
    cum, _ = pool.functions.observe([window, 0]).call()
    twap_tick = (cum[1] - cum[0]) // window
    spot_tick = slot0[1]
    return {
        "spot_tick": spot_tick,
        "twap_tick": twap_tick,
        "spot_price": price_from_sqrt(slot0[0]),
        "dev_bps": abs(spot_tick - twap_tick),
        "whsk_cheap": spot_tick > twap_tick,  # tick up = WHSK cheaper in USDT terms
        "liquidity": pool.functions.liquidity().call(),
    }


# ----------------------------------------------------------------------------- commands
def cmd_balances(_):
    for role, acct in ACCOUNTS.items():
        hsk = w3.eth.get_balance(acct.address)
        whsk = erc20(WHSK).functions.balanceOf(acct.address).call()
        usdt = erc20(USDT).functions.balanceOf(acct.address).call()
        print(f"{role:9s} {acct.address}  HSK={fmt(hsk)}  WHSK={fmt(whsk)}  USDT={fmt(usdt)}")


def cmd_wrap(args):
    acct = ACCOUNTS[args.frm]
    amt = Web3.to_wei(Decimal(args.amount), "ether")
    if args.unwrap:
        print(f"unwrap {args.amount} WHSK -> HSK ({args.frm})")
        send_tx(acct, erc20(WHSK, WHSK_ABI).functions.withdraw(amt))
    else:
        print(f"wrap {args.amount} HSK -> WHSK ({args.frm})")
        send_tx(acct, erc20(WHSK, WHSK_ABI).functions.deposit(), value=amt)


def cmd_swap(args):
    acct = ACCOUNTS[args.frm]
    token_in = USDT if args.in_token == "USDT" else WHSK
    token_out = WHSK if args.in_token == "USDT" else USDT
    amt = Web3.to_wei(Decimal(args.amount), "ether")
    print(f"swap {args.amount} {args.in_token} -> {'WHSK' if args.in_token=='USDT' else 'USDT'} via HSKSwap ({args.frm})")
    send_tx(acct, erc20(token_in).functions.approve(ROUTER, amt))
    params = (Web3.to_checksum_address(token_in), Web3.to_checksum_address(token_out), POOL_FEE,
              acct.address, amt, 0, 0)
    send_tx(acct, erc20(ROUTER, ROUTER_ABI).functions.exactInputSingle(params))


def cmd_deploy_vault(_):
    acct = ACCOUNTS["deployer"]
    with open(VAULT_ARTIFACT) as f:
        artifact = json.load(f)
    contract = w3.eth.contract(abi=artifact["abi"], bytecode=artifact["bytecode"]["object"])
    print(f"deploying AgentVault (router={ROUTER}, pool={POOL}, agent={ACCOUNTS['agent'].address})")
    rcpt = send_tx(acct, contract.constructor(
        Web3.to_checksum_address(ROUTER), Web3.to_checksum_address(POOL), ACCOUNTS["agent"].address))
    dep = {
        "vault": rcpt.contractAddress,
        "chainId": w3.eth.chain_id,
        "rpc": RPC_URL,
        "router": ROUTER, "pool": POOL, "usdt": USDT, "whsk": WHSK,
        "deployer": acct.address, "agent": ACCOUNTS["agent"].address,
        "deployTx": rcpt.transactionHash.hex(),
        "deployBlock": rcpt.blockNumber,
    }
    with open(DEPLOYMENT_FILE, "w") as f:
        json.dump(dep, f, indent=2)
    print(f"vault deployed at {dep['vault']}  (saved to deployment.json)")


def cmd_setup_vault(args):
    acct = ACCOUNTS["deployer"]
    vault, dep = vault_contract()
    pool = erc20(POOL, POOL_ABI)
    print("widening pool observation cardinality to 64 (already 64 on testnet; harmless if set)")
    try:
        send_tx(acct, pool.functions.increaseObservationCardinalityNext(64))
    except Exception as e:
        print(f"    skipped: {e}")
    for token, amount, sym in ((USDT, args.usdt, "USDT"), (WHSK, args.whsk, "WHSK")):
        amt = Web3.to_wei(Decimal(amount), "ether")
        if amt == 0:
            continue
        print(f"funding vault with {amount} {sym}")
        send_tx(acct, erc20(token).functions.approve(dep["vault"], amt))
        send_tx(acct, vault.functions.deposit(Web3.to_checksum_address(token), amt))
    print("snapshotting initial equity")
    send_tx(acct, vault.functions.snapshotEquity())
    cmd_set(args)


def cmd_set(args):
    acct = ACCOUNTS["deployer"]
    vault, _ = vault_contract()
    cur = dict(
        threshold=vault.functions.thresholdBps().call(),
        size=vault.functions.tradeSizeUsdt().call(),
        max_trades=vault.functions.maxTradesPerDay().call(),
        cap=vault.functions.dailyCapUsdt().call(),
        stoploss=vault.functions.stopLossBps().call(),
        slippage=vault.functions.slippageBps().call(),
        twap=vault.functions.twapWindow().call(),
        cooldown=vault.functions.cooldownSec().call(),
    )
    new = dict(
        threshold=args.threshold if args.threshold is not None else cur["threshold"],
        size=Web3.to_wei(Decimal(args.size), "ether") if args.size is not None else cur["size"],
        max_trades=args.max_trades if args.max_trades is not None else cur["max_trades"],
        cap=Web3.to_wei(Decimal(args.cap), "ether") if args.cap is not None else cur["cap"],
        stoploss=args.stoploss if args.stoploss is not None else cur["stoploss"],
        slippage=args.slippage if args.slippage is not None else cur["slippage"],
        twap=args.twap if args.twap is not None else cur["twap"],
        cooldown=args.cooldown if args.cooldown is not None else cur["cooldown"],
    )
    print(f"setStrategy: {new}")
    send_tx(acct, vault.functions.setStrategy(
        new["threshold"], new["size"], new["max_trades"], new["cap"],
        new["stoploss"], new["slippage"], new["twap"], new["cooldown"]))


def cmd_status(_):
    st = pool_state()
    print(f"POOL  USDT/WHSK (fee 0.05%)  {POOL}")
    print(f"  spot tick {st['spot_tick']}   TWAP(300s) tick {st['twap_tick']}   "
          f"spot price {st['spot_price']:.6f} USDT/WHSK")
    print(f"  deviation {st['dev_bps']} bps  ({'WHSK cheap vs TWAP' if st['whsk_cheap'] else 'WHSK rich vs TWAP'})"
          f"   pool liquidity {st['liquidity']}")
    try:
        vault, dep = vault_contract()
    except FileNotFoundError:
        print("VAULT not deployed yet (no deployment.json)")
        return
    u, w = vault.functions.positions().call()
    eq = vault.functions.equityUsdt().call()
    pnl = vault.functions.pnlBps().call()
    print(f"VAULT {dep['vault']}")
    print(f"  positions: {fmt(u)} USDT + {fmt(w)} WHSK   equity {fmt(eq)} USDT   PnL {pnl:+d} bps vs snapshot")
    print(f"  params: threshold={vault.functions.thresholdBps().call()}bps  size={fmt(vault.functions.tradeSizeUsdt().call())} USDT"
          f"  maxTrades/day={vault.functions.maxTradesPerDay().call()}  dailyCap={fmt(vault.functions.dailyCapUsdt().call())} USDT"
          f"  stopLoss={vault.functions.stopLossBps().call()}bps  slippage={vault.functions.slippageBps().call()}bps"
          f"  twap={vault.functions.twapWindow().call()}s  cooldown={vault.functions.cooldownSec().call()}s")
    print(f"  today: trades={vault.functions.tradesToday().call()}  spent={fmt(vault.functions.spentTodayUsdt().call())} USDT"
          f"   total trades={vault.functions.totalTrades().call()}  paused={vault.functions.paused().call()}  halted={vault.functions.halted().call()}")


def cmd_run(args):
    vault, _ = vault_contract()
    agent = ACCOUNTS["agent"]
    threshold = vault.functions.thresholdBps().call()
    window = vault.functions.twapWindow().call()
    print(f"agent monitoring pool (threshold {threshold} bps, TWAP {window}s, poll {args.poll}s, max {args.max_polls} polls)")
    for i in range(1, args.max_polls + 1):
        st = pool_state(window)
        ts = time.strftime("%H:%M:%S")
        direction = "BUY WHSK (cheap)" if st["whsk_cheap"] else "SELL WHSK (rich)"
        # pre-flight: respect the vault's own clock/counters so we don't burn gas on a certain revert
        last = vault.functions.lastTradeAt().call()
        cd = vault.functions.cooldownSec().call()
        now = w3.eth.get_block("latest")["timestamp"]
        if st["dev_bps"] >= threshold and now < last + cd:
            print(f"[{ts}] poll {i}: deviation {st['dev_bps']} bps >= {threshold} but vault cooldown active "
                  f"({last + cd - now}s left) -> waiting")
        elif st["dev_bps"] >= threshold:
            print(f"[{ts}] poll {i}: deviation {st['dev_bps']} bps >= {threshold} -> SIGNAL {direction} -> executeTrade()")
            try:
                rcpt = send_tx(agent, vault.functions.executeTrade())
                logs = vault.events.TradeExecuted().process_receipt(rcpt, errors=DISCARD)
                for lg in logs:
                    a = lg["args"]
                    print(f"    TRADE EXECUTED: {'BUY' if a['buyWhsk'] else 'SELL'} WHSK  in={fmt(a['amountIn'])} "
                          f"out={fmt(a['amountOut'])}  dev={a['deviationBps']}bps  equityAfter={fmt(a['equityAfterUsdt'])} USDT")
                if args.once:
                    return
            except ContractLogicError as e:
                print(f"    vault declined: {e}")
            except Exception as e:
                print(f"    executeTrade failed: {e}")
        else:
            print(f"[{ts}] poll {i}: deviation {st['dev_bps']} bps < {threshold} -> no trade "
                  f"(spot {st['spot_price']:.6f} USDT/WHSK)")
        if i < args.max_polls:
            time.sleep(args.poll)


def cmd_pause(args):
    vault, _ = vault_contract()
    send_tx(ACCOUNTS["deployer"], vault.functions.setPaused(not args.resume))
    print("vault", "resumed" if args.resume else "paused")


def cmd_chat(_):
    print("Horizon Agent Trader — conversational interface. Commands: status | run | set threshold N | "
          "set size X | set risk low|medium|high | pause | resume | quit")
    risk_presets = {"low": (200, "0.02"), "medium": (100, "0.05"), "high": (50, "0.10")}
    while True:
        try:
            line = input("you> ").strip()
        except EOFError:
            return
        if not line:
            continue
        parts = line.split()
        try:
            if parts[0] == "quit":
                return
            elif parts[0] == "status":
                cmd_status(None)
            elif parts[0] == "run":
                cmd_run(argparse.Namespace(poll=5, max_polls=6, once=False))
            elif parts[0] == "pause":
                cmd_pause(argparse.Namespace(resume=False))
            elif parts[0] == "resume":
                cmd_pause(argparse.Namespace(resume=True))
            elif parts[0] == "set" and parts[1] == "threshold":
                cmd_set(argparse.Namespace(threshold=int(parts[2]), size=None, max_trades=None, cap=None,
                                           stoploss=None, slippage=None, twap=None, cooldown=None))
            elif parts[0] == "set" and parts[1] == "size":
                cmd_set(argparse.Namespace(threshold=None, size=parts[2], max_trades=None, cap=None,
                                           stoploss=None, slippage=None, twap=None, cooldown=None))
            elif parts[0] == "set" and parts[1] == "risk" and parts[2] in risk_presets:
                th, sz = risk_presets[parts[2]]
                cmd_set(argparse.Namespace(threshold=th, size=sz, max_trades=None, cap=None,
                                           stoploss=None, slippage=None, twap=None, cooldown=None))
            else:
                print("agent> I don't understand that yet. Try: status / run / set threshold 80 / set size 0.03 / set risk low / pause / resume")
        except Exception as e:
            print(f"agent> error: {e}")


def main():
    p = argparse.ArgumentParser(description="Horizon Agent Trader client")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("balances")
    w = sub.add_parser("wrap"); w.add_argument("--from", dest="frm", default="agent"); w.add_argument("--amount", required=True); w.add_argument("--unwrap", action="store_true")
    s = sub.add_parser("swap"); s.add_argument("--from", dest="frm", default="agent"); s.add_argument("--in", dest="in_token", choices=["USDT", "WHSK"], required=True); s.add_argument("--amount", required=True)
    sub.add_parser("deploy-vault")
    sv = sub.add_parser("setup-vault")
    sv.add_argument("--usdt", default="0"); sv.add_argument("--whsk", default="0")
    for sp in (sv, sub.add_parser("set")):
        sp.add_argument("--threshold", type=int); sp.add_argument("--size"); sp.add_argument("--max-trades", type=int)
        sp.add_argument("--cap"); sp.add_argument("--stoploss", type=int); sp.add_argument("--slippage", type=int)
        sp.add_argument("--twap", type=int); sp.add_argument("--cooldown", type=int)
    sub.add_parser("status")
    r = sub.add_parser("run"); r.add_argument("--poll", type=int, default=10); r.add_argument("--max-polls", type=int, default=30); r.add_argument("--once", action="store_true")
    pa = sub.add_parser("pause"); pa.add_argument("--resume", action="store_true")
    sub.add_parser("chat")

    args = p.parse_args()
    print(f"RPC {RPC_URL}  chainId {w3.eth.chain_id}  block {w3.eth.block_number}")
    {
        "balances": cmd_balances, "wrap": cmd_wrap, "swap": cmd_swap,
        "deploy-vault": cmd_deploy_vault, "setup-vault": cmd_setup_vault,
        "set": cmd_set, "status": cmd_status, "run": cmd_run,
        "pause": cmd_pause, "chat": cmd_chat,
    }[args.cmd](args)


if __name__ == "__main__":
    main()
