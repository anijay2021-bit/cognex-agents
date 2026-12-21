"""Vajra indicators - identical maths to the 2023-2026 backtest (ut_carry.py).
Input: list of 1-minute spot candles (date_int, hhmm_int, o, h, l, c)."""
import math

def to_min(hm): return (hm // 100) * 60 + hm % 100

def build_bars(candles, tf):
    """Bucket 1-min candles into tf-minute bars counted from 09:15.
    Bar = [key(date,bucket), high, low, close, last_hhmm]."""
    bars, cur = [], None
    for d, hm, o, h, l, c in candles:
        k = (d, (to_min(hm) - 555) // tf)
        if cur and cur[0] == k:
            cur[1] = max(cur[1], h); cur[2] = min(cur[2], l); cur[3] = c; cur[4] = hm
        else:
            if cur: bars.append(cur)
            cur = [k, h, l, c, hm]
    if cur: bars.append(cur)
    return bars

def bar_end_hm(bucket, tf):
    """Last minute (hhmm) that belongs to this bucket, capped at 15:29."""
    m = min(555 + tf * bucket + tf - 1, 15 * 60 + 29)
    return (m // 60) * 100 + m % 60

def wma(x, n):
    out = [None] * len(x); w = list(range(1, n + 1)); s = sum(w)
    for i in range(n - 1, len(x)):
        seg = x[i - n + 1:i + 1]
        if None in seg: continue
        out[i] = sum(a * b for a, b in zip(seg, w)) / s
    return out

def hma(x, n):
    a = wma(x, int(round(n / 2))); b = wma(x, n)
    d = [(2 * p - q) if (p is not None and q is not None) else None for p, q in zip(a, b)]
    return wma(d, int(round(math.sqrt(n))))

def ut_signals(bars, key, atrp, hman):
    """Returns per-bar list of (signal, hma_dir): signal +1 buy / -1 sell / 0,
    hma_dir +1 rising / -1 falling / 0 unknown."""
    n = len(bars)
    C = [b[3] for b in bars]; H = hma(C, hman)
    TR = [bars[0][1] - bars[0][2]] + [max(bars[i][1] - bars[i][2], abs(bars[i][1] - C[i - 1]), abs(bars[i][2] - C[i - 1])) for i in range(1, n)]
    A = [None] * n
    for i in range(atrp - 1, n):
        A[i] = sum(TR[i - atrp + 1:i + 1]) / atrp if A[i - 1] is None else (A[i - 1] * (atrp - 1) + TR[i]) / atrp
    stop = [None] * n; out = [(0, 0)] * n
    for i in range(n):
        if A[i] is None: continue
        c = C[i]; nl = key * A[i]
        if stop[i - 1] is None:
            stop[i] = c - nl; continue
        ps = stop[i - 1]; pc = C[i - 1]
        if c > ps and pc > ps: stop[i] = max(ps, c - nl)
        elif c < ps and pc < ps: stop[i] = min(ps, c + nl)
        elif c > ps: stop[i] = c - nl
        else: stop[i] = c + nl
        s = 1 if (c > stop[i] and pc <= ps) else (-1 if (c < stop[i] and pc >= ps) else 0)
        hd = 0 if (H[i] is None or H[i - 1] is None) else (1 if H[i] > H[i - 1] else -1)
        out[i] = (s, hd)
    return out

def opening_range(candles, day, orb_end_hm):
    hs = [h for d, hm, o, h, l, c in candles if d == day and hm <= orb_end_hm]
    ls = [l for d, hm, o, h, l, c in candles if d == day and hm <= orb_end_hm]
    return (max(hs), min(ls)) if hs else None

def passes_filter(sig, hd, close, orb, bar_end, orb_end=919):
    """Backtest rule: HMA agrees, bar ends after the range, close beyond the range."""
    return (orb is not None and hd == sig and bar_end >= orb_end and
            ((sig > 0 and close > orb[0]) or (sig < 0 and close < orb[1])))
