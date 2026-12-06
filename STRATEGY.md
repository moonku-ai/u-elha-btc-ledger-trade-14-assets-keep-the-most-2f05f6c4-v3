# STRATEGY.md — BTC Ledger v3

## Idea

The dev window (1–4 Dec 2026, 288 fifteen-minute candles) has two regimes: a
flat first half and a rising second half (+9.4% across all three assets).
Buy-and-hold ETH alone scores 1.069e12 pBTC; the score is the final BTC
times one minus the worst drawdown, so the plan is to (a) hold the smoothest
riser through the whole window, (b) add a second, higher-beta leg only on
real dips, and (c) bank the leg's gains in tranches instead of trailing them
away in chop.

## Rules

**Core — ETH, 67% of holdings, bought on the first step.**
ETH is the smoothest asset (max drawdown 1.81% vs SOL 3.60%, RAY 4.73%).
A guard sells the whole core if ETH closes 3% below its peak since the buy.
The guard never fired on the dev window; it exists for the final window.

**Leg — RAY, 33% of holdings (afford-capped).**
RAY is the most volatile asset (45.7 bp per step) with the most zigzag
(up-sum 45.9% over 52 legs at a 0.6% threshold). The leg buys when RAY closes
3% below its rolling-48-close high — a real dip, not noise: at 2% the
signal fires on noise and loses to fees.
The buy size is capped by the BTC actually held (`min(33, BTC*100/E)`):
after the core buy only 33% of holdings is cash, and once the core has
appreciated a flat 33% order is rejected for insufficient BTC. Capping the
size keeps the leg re-enterable after every sale.

**Leg exits — take-profit +12%, trailing stop 10%.**
The leg sells at +12% above its entry, or 10% below its peak since entry,
whichever comes first. A fixed take-profit (rather than a tight trailing
stop) is the key difference from a pure trailing design: in a rising market
it banks the gain and frees cash to re-buy the next dip, instead of giving
the gain back while waiting for a trailing stop to trigger. The 10% trail
is a safety net for a leg that never reaches its target.

## What was tried and dropped

- A SOL leg beside the RAY leg: SOL dips are rare and the leg never fired
  on the winning configuration; adding it only added drawdown.
- Trend (moving-average) filters on leg entries: they cut the winners and
  scored far worse.
- Partial profit-taking (sell half at +6%): scored below the live version.
- Vol-scaled leg sizing and cooldowns after exits: no measurable gain.
- Core rotation between ETH and SOL by trailing momentum: no gain over
  plain ETH (the two are +0.78 correlated).

## Local results (exact replay of the kit engine, pure Python)

| Version | Dev score (pBTC) | Final (pBTC) | Drawdown | Trades |
|---|---|---|---|---|
| Buy-hold ETH | 1,068,867,639,025 | 1,088,572,647,063 | 18,101 ppm | 1 |
| Buy-hold RAY | 1,040,418,685,901 | 1,092,052,539,912 | 47,281 ppm | 1 |
| Kit momentum baseline | 620,892,344,722 | 787,967,223,127 | 212,032 ppm | 440 |
| **v3 (this entry)** | **1,087,576,225,483** | **1,106,900,168,440** | **17,457 ppm** | **4** |

Robustness (same synthetic windows for every candidate): bear-flipped
returns ratio 0.81, shuffled-returns ratio 0.88–0.99, flat-half score and
rising-half score both above the previous live version.

## Implementation notes

`main.py` is pure Python stdlib and uses exact integer arithmetic throughout
(all amounts in pBTC, all ratios by cross-multiplication — no floats). The
bot tracks its own fills exactly: an order decided on a line fills at the
next candle's open of that asset, which the bot reads off that asset's next
line. A line it cannot parse is answered with a hold, so the bot never
breaks lockstep.
