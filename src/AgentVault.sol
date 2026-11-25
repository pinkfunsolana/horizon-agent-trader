// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {TickMath} from "./TickMath.sol";

interface IERC20 {
    function balanceOf(address account) external view returns (uint256);
    function transfer(address to, uint256 amount) external returns (bool);
    function transferFrom(address from, address to, uint256 amount) external returns (bool);
    function approve(address spender, uint256 amount) external returns (bool);
    function decimals() external view returns (uint8);
}

interface ISwapRouter02 {
    struct ExactInputSingleParams {
        address tokenIn;
        address tokenOut;
        uint24 fee;
        address recipient;
        uint256 amountIn;
        uint256 amountOutMinimum;
        uint160 sqrtPriceLimitX96;
    }

    function exactInputSingle(ExactInputSingleParams calldata params) external payable returns (uint256 amountOut);
}

interface IUniswapV3Pool {
    function slot0()
        external
        view
        returns (
            uint160 sqrtPriceX96,
            int24 tick,
            uint16 observationIndex,
            uint16 observationCardinality,
            uint16 observationCardinalityNext,
            uint32 feeProtocol,
            bool unlocked
        );

    function observe(uint32[] calldata secondsAgos)
        external
        view
        returns (int56[] memory tickCumulatives, uint160[] memory secondsPerLiquidityCumulativeX128s);

    function token0() external view returns (address);
    function token1() external view returns (address);
    function fee() external view returns (uint24);
}

/// @title AgentVault — on-chain risk-managed trading vault for an AI agent on HSKSwap (HSK Chain)
/// @notice The vault holds USDT (token0, quote) and WHSK (token1, base) and lets ONE authorized
///         agent execute mean-reversion trades against the pool TWAP. Every risk rule the track
///         asks for — deviation threshold, position size, daily trade/spend caps, trade cooldown,
///         slippage cap and a hard stop-loss — is enforced HERE, on-chain, not in the bot.
///         The off-chain agent can only trigger `executeTrade()`; it cannot break the rules.
contract AgentVault {
    // ---------- immutable configuration ----------
    ISwapRouter02 public immutable router;
    IUniswapV3Pool public immutable pool;
    IERC20 public immutable usdt; // token0 (quote)
    IERC20 public immutable whsk; // token1 (base)
    uint24 public immutable poolFee;

    // ---------- roles ----------
    address public owner;
    address public agent;

    // ---------- strategy parameters (owner-adjustable, e.g. via the chat interface) ----------
    uint256 public thresholdBps; // min |spot - TWAP| deviation (bps) required to trade
    uint256 public tradeSizeUsdt; // notional per trade, in USDT (18 dp)
    uint256 public maxTradesPerDay;
    uint256 public dailyCapUsdt; // max total notional traded per day, USDT
    uint256 public stopLossBps; // halt when equity drawdown from initialEquity >= this
    uint256 public slippageBps; // min-out protection vs TWAP price
    uint32 public twapWindow; // TWAP lookback, seconds
    uint256 public cooldownSec; // min seconds between trades
    bool public paused;

    // ---------- state ----------
    uint256 public initialEquityUsdt; // equity snapshot used for PnL + stop-loss
    uint256 public totalTrades;
    uint256 public lastTradeAt;
    bool public halted; // stop-loss tripped

    uint256 private _dayIndex;
    uint256 private _tradesToday;
    uint256 private _spentTodayUsdt;

    // ---------- events ----------
    event TradeExecuted(
        bool buyWhsk, uint256 amountIn, uint256 amountOut, int24 spotTick, int24 twapTick, uint256 deviationBps, uint256 equityAfterUsdt
    );
    event StrategyUpdated(
        uint256 thresholdBps,
        uint256 tradeSizeUsdt,
        uint256 maxTradesPerDay,
        uint256 dailyCapUsdt,
        uint256 stopLossBps,
        uint256 slippageBps,
        uint32 twapWindow,
        uint256 cooldownSec
    );
    event EquitySnapshotted(uint256 equityUsdt);
    event StopLossTriggered(uint256 equityUsdt, uint256 initialEquityUsdt);
    event Paused(bool paused);
    event Deposited(address token, uint256 amount);
    event Withdrawn(address token, address to, uint256 amount);
    event AgentUpdated(address agent);

    modifier onlyOwner() {
        require(msg.sender == owner, "not owner");
        _;
    }

    modifier onlyAgent() {
        require(msg.sender == agent || msg.sender == owner, "not agent");
        _;
    }

    constructor(address _router, address _pool, address _agent) {
        router = ISwapRouter02(_router);
        pool = IUniswapV3Pool(_pool);
        usdt = IERC20(pool.token0());
        whsk = IERC20(pool.token1());
        poolFee = pool.fee();
        owner = msg.sender;
        agent = _agent;

        // conservative defaults; owner tunes via setStrategy()
        thresholdBps = 100; // 1.00%
        tradeSizeUsdt = 5e16; // 0.05 USDT
        maxTradesPerDay = 10;
        dailyCapUsdt = 1e18; // 1 USDT
        stopLossBps = 1000; // 10%
        slippageBps = 100; // 1%
        twapWindow = 300; // 5 minutes
        cooldownSec = 30;

        usdt.approve(_router, type(uint256).max);
        whsk.approve(_router, type(uint256).max);
    }

    // ---------- owner: funding ----------
    function deposit(address token, uint256 amount) external onlyOwner {
        require(token == address(usdt) || token == address(whsk), "bad token");
        require(IERC20(token).transferFrom(msg.sender, address(this), amount), "transfer failed");
        emit Deposited(token, amount);
    }

    function withdraw(address token, address to, uint256 amount) external onlyOwner {
        require(IERC20(token).transfer(to, amount), "transfer failed");
        emit Withdrawn(token, to, amount);
    }

    /// @notice Snapshot current equity as the PnL / stop-loss baseline. Call after funding.
    function snapshotEquity() external onlyOwner {
        initialEquityUsdt = equityUsdt();
        emit EquitySnapshotted(initialEquityUsdt);
    }

    // ---------- owner: strategy & control ----------
    function setStrategy(
        uint256 _thresholdBps,
        uint256 _tradeSizeUsdt,
        uint256 _maxTradesPerDay,
        uint256 _dailyCapUsdt,
        uint256 _stopLossBps,
        uint256 _slippageBps,
        uint32 _twapWindow,
        uint256 _cooldownSec
    ) external onlyOwner {
        require(_thresholdBps > 0 && _thresholdBps <= 5000, "threshold");
        require(_stopLossBps > 0 && _stopLossBps < 10000, "stoploss");
        require(_slippageBps <= 5000, "slippage");
        require(_twapWindow >= 10 && _twapWindow <= 86400, "twap window");
        thresholdBps = _thresholdBps;
        tradeSizeUsdt = _tradeSizeUsdt;
        maxTradesPerDay = _maxTradesPerDay;
        dailyCapUsdt = _dailyCapUsdt;
        stopLossBps = _stopLossBps;
        slippageBps = _slippageBps;
        twapWindow = _twapWindow;
        cooldownSec = _cooldownSec;
        emit StrategyUpdated(
            _thresholdBps, _tradeSizeUsdt, _maxTradesPerDay, _dailyCapUsdt, _stopLossBps, _slippageBps, _twapWindow, _cooldownSec
        );
    }

    function setAgent(address _agent) external onlyOwner {
        agent = _agent;
        emit AgentUpdated(_agent);
    }

    function setPaused(bool _paused) external onlyOwner {
        paused = _paused;
        emit Paused(_paused);
    }

    /// @notice Clear a stop-loss halt (owner only, after reviewing the vault).
    function resetHalt() external onlyOwner {
        halted = false;
        initialEquityUsdt = equityUsdt();
        emit EquitySnapshotted(initialEquityUsdt);
    }

    // ---------- views: prices, positions, PnL ----------
    /// @notice USDT value of 1 WHSK (1e18-scaled) implied by a sqrtPriceX96.
    ///         (sqrtPriceX96 / 2^96)^2 is WHSK-per-USDT for this pool (token0=USDT, token1=WHSK),
    ///         so USDT-per-WHSK is its inverse: 2^192 * 1e18 / sqrtPriceX96^2.
    ///         Verified empirically against the live testnet pool (25 WHSK -> ~1,860 USDT swap).
    function _priceFromSqrt(uint160 sqrtPriceX96) internal pure returns (uint256) {
        return (1e18 << 192) / (uint256(sqrtPriceX96) * uint256(sqrtPriceX96));
    }

    function spotPriceUsdtPerWhsk() public view returns (uint256) {
        (uint160 sqrtPriceX96,,,,,,) = pool.slot0();
        return _priceFromSqrt(sqrtPriceX96);
    }

    function spotTick() public view returns (int24 tick) {
        (, tick,,,,,) = pool.slot0();
    }

    function twapTick() public view returns (int24) {
        uint32[] memory secs = new uint32[](2);
        secs[0] = twapWindow;
        secs[1] = 0;
        (int56[] memory cum,) = pool.observe(secs);
        return int24((cum[1] - cum[0]) / int56(uint56(twapWindow)));
    }

    function twapPriceUsdtPerWhsk() public view returns (uint256) {
        return _priceFromSqrt(TickMath.getSqrtRatioAtTick(twapTick()));
    }

    /// @notice Current deviation of spot vs TWAP in bps (1 tick ~= 1 bp) and its direction.
    function deviation() public view returns (uint256 devBps, bool whskCheap) {
        int24 s = spotTick();
        int24 t = twapTick();
        int256 diff = int256(s) - int256(t);
        devBps = uint256(diff < 0 ? -diff : diff);
        whskCheap = diff > 0; // tick up = more WHSK per USDT = WHSK cheaper vs TWAP
        return (devBps, whskCheap);
    }

    function positions() public view returns (uint256 usdtBal, uint256 whskBal) {
        return (usdt.balanceOf(address(this)), whsk.balanceOf(address(this)));
    }

    function equityUsdt() public view returns (uint256) {
        (uint256 u, uint256 w) = positions();
        return u + (w * spotPriceUsdtPerWhsk()) / 1e18;
    }

    /// @notice Signed PnL in bps vs the equity snapshot (negative = loss).
    function pnlBps() public view returns (int256) {
        if (initialEquityUsdt == 0) return 0;
        int256 diff = int256(equityUsdt()) - int256(initialEquityUsdt);
        return (diff * 10000) / int256(initialEquityUsdt);
    }

    function tradesToday() public view returns (uint256) {
        return block.timestamp / 1 days == _dayIndex ? _tradesToday : 0;
    }

    function spentTodayUsdt() public view returns (uint256) {
        return block.timestamp / 1 days == _dayIndex ? _spentTodayUsdt : 0;
    }

    // ---------- the trade ----------
    /// @notice Evaluate the signal and, if every on-chain rule passes, execute ONE mean-reversion
    ///         trade on HSKSwap. Reverts (with a reason the agent logs) when there is no trade.
    function executeTrade()
        external
        onlyAgent
        returns (bool buyWhsk, uint256 amountIn, uint256 amountOut, uint256 devBps)
    {
        require(!paused, "paused");
        require(!halted, "halted: stop-loss");

        // --- stop-loss gate (checked before every trade) ---
        if (initialEquityUsdt > 0) {
            uint256 eq = equityUsdt();
            if (eq * 10000 < initialEquityUsdt * (10000 - stopLossBps)) {
                halted = true;
                emit StopLossTriggered(eq, initialEquityUsdt);
                revert("stop-loss triggered");
            }
        }

        // --- daily limits ---
        uint256 today = block.timestamp / 1 days;
        if (today != _dayIndex) {
            _dayIndex = today;
            _tradesToday = 0;
            _spentTodayUsdt = 0;
        }
        require(_tradesToday < maxTradesPerDay, "daily trade cap");
        require(_spentTodayUsdt + tradeSizeUsdt <= dailyCapUsdt, "daily spend cap");
        require(block.timestamp >= lastTradeAt + cooldownSec, "cooldown");

        // --- signal: spot vs TWAP deviation ---
        int24 sTick = spotTick();
        int24 tTick = twapTick();
        int256 diff = int256(sTick) - int256(tTick);
        devBps = uint256(diff < 0 ? -diff : diff);
        require(devBps >= thresholdBps, "no signal: deviation below threshold");

        uint256 twapPrice = _priceFromSqrt(TickMath.getSqrtRatioAtTick(tTick)); // USDT per WHSK, 1e18
        buyWhsk = diff > 0; // spot tick above TWAP tick -> WHSK is cheap vs TWAP -> buy the dip

        if (buyWhsk) {
            // WHSK cheap vs TWAP -> spend USDT, buy WHSK. Min-out priced off TWAP, not spot.
            amountIn = tradeSizeUsdt;
            require(usdt.balanceOf(address(this)) >= amountIn, "insufficient USDT");
            uint256 expectedOut = (amountIn * 1e18) / twapPrice;
            uint256 minOut = (expectedOut * (10000 - slippageBps)) / 10000;
            amountOut = router.exactInputSingle(
                ISwapRouter02.ExactInputSingleParams({
                    tokenIn: address(usdt),
                    tokenOut: address(whsk),
                    fee: poolFee,
                    recipient: address(this),
                    amountIn: amountIn,
                    amountOutMinimum: minOut,
                    sqrtPriceLimitX96: 0
                })
            );
        } else {
            // WHSK expensive vs TWAP -> sell WHSK worth tradeSizeUsdt (at TWAP) for USDT.
            amountIn = (tradeSizeUsdt * 1e18) / twapPrice;
            require(whsk.balanceOf(address(this)) >= amountIn, "insufficient WHSK");
            uint256 minOut = (tradeSizeUsdt * (10000 - slippageBps)) / 10000;
            amountOut = router.exactInputSingle(
                ISwapRouter02.ExactInputSingleParams({
                    tokenIn: address(whsk),
                    tokenOut: address(usdt),
                    fee: poolFee,
                    recipient: address(this),
                    amountIn: amountIn,
                    amountOutMinimum: minOut,
                    sqrtPriceLimitX96: 0
                })
            );
        }

        _tradesToday += 1;
        _spentTodayUsdt += tradeSizeUsdt;
        totalTrades += 1;
        lastTradeAt = block.timestamp;

        emit TradeExecuted(buyWhsk, amountIn, amountOut, sTick, tTick, devBps, equityUsdt());
        return (buyWhsk, amountIn, amountOut, devBps);
    }
}
