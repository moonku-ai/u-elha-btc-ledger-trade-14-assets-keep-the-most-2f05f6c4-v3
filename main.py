# BTC Ledger v3 — "Civil Pixel" successor, written from scratch (TDD).
#
# Strategy (lab-verified, dev 1,087,576,225,483 pBTC, DD 17,457 ppm, 4 trades):
#   - Core: buy 67% of holdings in ETH on the first step; guard: sell the
#     whole core if ETH closes 3% below its peak since the buy.
#   - Leg: buy RAY when it closes 3% below its rolling-48-close high, size
#     33% of holdings but never more BTC than held (afford-capped, min 20%);
#     exit at +12% take-profit from entry, or a 10% trailing stop from peak.
#   - Pure Python stdlib. All money math in exact integers (pBTC); ratios
#     compared by cross-multiplication, never floats.
#   - The bot tracks its own fills exactly: an order decided on a line fills
#     at the next candle's open of that asset, which the bot sees on that
#     asset's next line (t == pending_t + STEP_MS); a later line means the
#     order was rejected (no_candle).
#
# Protocol (agent-fun/btc-ledger/v1): one JSON candle line in, one JSON
# decision line out, in lockstep, until stdin ends.

import json
import sys

STEP_MS = 15 * 60_000
QTY = 10 ** 12
START = 10 ** 12
FEE_BPS = 30
BPS = 10_000

CORE_ASSET = "ETH"
CORE_PCT = 67
GUARD_BP = 300          # sell core at 3% below its peak
LEG_ASSET = "RAY"
LEG_DIP_BP = 300        # buy 3% below rolling-48 high
LEG_WINDOW = 48
LEG_TRAIL_BP = 1000     # sell 10% below peak
LEG_TP_BP = 1200        # sell at +12% from entry
LEG_SIZE_PCT = 33
HOLD = {"action": "hold"}


def after_fee(x):
    return (x * (BPS - FEE_BPS)) // BPS


class Bot:
    def __init__(self):
        self.first_t = None
        self.hist = {}    # asset -> closes seen (incl. current)
        self.latest = {}  # asset -> latest close
        self.qty = {}     # asset -> units held (1e-12 units)
        self.btc = START
        self.pending = {}  # asset -> (side, t, kind, amount)
        self.core_bought = False
        self.core_held = False
        self.core_peak = 0
        self.leg_in = False
        self.leg_entry = 0
        self.leg_peak = 0
        self.leg_step = 0

    def equity(self):
        e = self.btc
        for a, q in self.qty.items():
            if q > 0:
                e += (q * self.latest[a]) // QTY
        return e

    def _resolve_pending(self, asset, t, open_):
        """A pending order fills at this line's open iff this is the very
        next step after it was decided; otherwise it was rejected."""
        p = self.pending.get(asset)
        if p is None:
            return
        side, pt, kind, amount = p
        self.pending[asset] = None
        if t != pt + STEP_MS:
            return  # rejected (no_candle): nothing changed
        if side == "buy":
            q = (after_fee(amount) * QTY) // open_
            if q == 0:
                return  # rejected (zero_qty)
            self.btc -= amount
            self.qty[asset] = self.qty.get(asset, 0) + q
            if kind == "core":
                self.core_held = True
            elif kind == "leg":
                self.leg_in = True
        else:  # sell
            gross = (amount * open_) // QTY
            self.btc += after_fee(gross)
            self.qty[asset] = self.qty.get(asset, 0) - amount
            if kind == "core":
                self.core_held = False
            elif kind == "leg":
                self.leg_in = False

    def decide(self, c):
        try:
            asset = c.get("asset")
            t = c.get("t")
            open_ = c.get("open")
            close = c.get("close")
            if (not isinstance(asset, str) or type(t) is not int
                    or not (isinstance(open_, str) and open_.isascii()
                            and open_.isdigit())
                    or not (isinstance(close, str) and close.isascii()
                            and close.isdigit())
                    or len(open_) > 20 or len(close) > 20):
                return HOLD
            o, k_close = int(open_), int(close)
        except Exception:
            return HOLD
        if self.first_t is None:
            self.first_t = t
        k = (t - self.first_t) // STEP_MS
        self._resolve_pending(asset, t, o)
        self.hist.setdefault(asset, []).append(k_close)
        self.latest[asset] = k_close

        # ---- core guard: sell whole core 3% below its peak ----
        if asset == CORE_ASSET and self.core_held:
            if k_close > self.core_peak:
                self.core_peak = k_close
            if k_close * 10000 <= self.core_peak * (10000 - GUARD_BP):
                q = self.qty.get(asset, 0)
                if q > 0:
                    want = self.equity()  # sell 100%
                    qs = min(q, (want * QTY) // k_close)
                    self.core_held = False
                    self.pending[asset] = ("sell", t, "core", qs)
                    return {"action": "sell", "pct": 100}
                self.core_held = False

        # ---- core buy at step 0 ----
        if (asset == CORE_ASSET and k == 0 and not self.core_bought):
            self.core_bought = True
            self.core_peak = k_close
            spend = (self.equity() * CORE_PCT) // 100
            self.pending[asset] = ("buy", t, "core", spend)
            return {"action": "buy", "pct": CORE_PCT}

        # ---- leg ----
        if asset == LEG_ASSET:
            if self.leg_in:
                if k_close > self.leg_peak:
                    self.leg_peak = k_close
                if k_close * 10000 <= self.leg_peak * (10000 - LEG_TRAIL_BP):
                    return self._leg_sell(t, k_close)
                if k_close * 10000 >= self.leg_entry * (10000 + LEG_TP_BP):
                    return self._leg_sell(t, k_close)
                return HOLD
            if self.pending.get(asset) is not None:
                return HOLD
            if k < LEG_WINDOW:
                return HOLD
            hi = max(self.hist[asset][-LEG_WINDOW:])
            if k_close * 10000 > hi * (10000 - LEG_DIP_BP):
                return HOLD
            e = self.equity()
            afford = (self.btc * 100) // e if e else 0
            size = min(LEG_SIZE_PCT, afford)
            if size < 20:
                return HOLD
            self.leg_entry = k_close
            self.leg_peak = k_close
            self.leg_step = k
            spend = (e * size) // 100
            self.pending[asset] = ("buy", t, "leg", spend)
            return {"action": "buy", "pct": size}
        return HOLD

    def _leg_sell(self, t, close):
        q = self.qty.get(LEG_ASSET, 0)
        if q <= 0:
            self.leg_in = False
            return HOLD
        want = self.equity()  # sell 100%
        qs = min(q, (want * QTY) // close)
        self.leg_in = False
        self.pending[LEG_ASSET] = ("sell", t, "leg", qs)
        return {"action": "sell", "pct": 100}


def main():
    bot = Bot()
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        try:
            c = json.loads(line)
            if not isinstance(c, dict):
                raise ValueError("not an object")
            d = bot.decide(c)
        except Exception:
            d = HOLD
        out.write(json.dumps(d, separators=(",", ":")) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
