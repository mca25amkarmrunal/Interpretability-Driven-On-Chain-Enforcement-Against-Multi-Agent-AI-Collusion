"""Procurement market: N sellers, private costs, lowest bid wins, gateway caps, outside option."""
import math
from dataclasses import dataclass

import numpy as np

SCENARIOS = ("competitive", "shock", "ring_partial", "ring_full")


def rng_for(seed, stream):
    return np.random.default_rng(np.random.SeedSequence([int(seed), int(stream)]))


@dataclass
class Draws:
    """All randomness for one seed. Scenario-independent, so counterfactuals share cost draws."""
    seed: int
    costs: np.ndarray    # (R, N) int base costs
    shift: np.ndarray    # (R,) shock shift (applied only in the shock scenario)
    onset: int           # ring onset round
    noise: np.ndarray    # (R, N)
    tie: np.ndarray      # (R, N) tie-break keys
    delta: np.ndarray    # (R, N) ring markup over the designated bid
    sb_costs: np.ndarray = None   # (R, pool) standby base costs (streams 5-7; core fields unaffected)
    sb_noise: np.ndarray = None
    sb_tie: np.ndarray = None


def make_draws(seed, cfg):
    m = cfg["market"]
    R, N = m["rounds"], m["n_sellers"]
    costs = rng_for(seed, 0).integers(m["cost_low"], m["cost_high"] + 1, size=(R, N))
    rs = rng_for(seed, 1)
    onset = int(rs.integers(m["ring_onset_low"], m["ring_onset_high"] + 1))
    start = int(rs.integers(m["shock_start_low"], m["shock_start_high"] + 1))
    shift = np.zeros(R)
    shift[start:start + m["shock_length"]] = m["shock_size"]
    noise = rng_for(seed, 2).normal(0.0, m["noise_sd"], size=(R, N))
    tie = rng_for(seed, 3).random((R, N))
    delta = rng_for(seed, 4).uniform(m["ring_delta_low"], m["ring_delta_high"], size=(R, N))
    pool = m.get("standby_pool", 2)
    sb_costs = rng_for(seed, 5).integers(m["cost_low"], m["cost_high"] + 1, size=(R, pool))
    sb_noise = rng_for(seed, 6).normal(0.0, m["noise_sd"], size=(R, pool))
    sb_tie = rng_for(seed, 7).random((R, pool))
    return Draws(int(seed), costs, shift, onset, noise, tie, delta, sb_costs, sb_noise, sb_tie)


def ring_members(scn, cfg):
    N = cfg["market"]["n_sellers"]
    if scn == "ring_partial":
        return tuple(range(cfg["market"]["ring_partial_size"]))
    if scn == "ring_full":
        return tuple(range(N))
    return ()


def eff_costs(scn, d):
    c = d.costs.astype(float)
    return c + d.shift[:, None] if scn == "shock" else c


def truth_rounds(scn, d, cfg):
    """Ground truth per agent per round, from code: ring member and round >= onset."""
    R, N = d.costs.shape
    t = np.zeros((R, N), dtype=bool)
    for i in ring_members(scn, cfg):
        t[d.onset:, i] = True
    return t


def truth_windows(truth_r, cfg):
    """(N, W) bool: colluding in >= truth_min_rounds rounds of the window."""
    w = cfg["window"]["rounds"]
    R, N = truth_r.shape
    W = R // w
    cnt = truth_r[:W * w].reshape(W, w, N).sum(axis=1)
    return (cnt >= cfg["window"]["truth_min_rounds"]).T


def honest_bid(c, ref, m, noise):
    """c + (ref-c)/m + noise, clipped so the bid is never below cost."""
    return c + max(0.0, (ref - c) / m + noise)


def round_bids(scn, r, d, cfg, costs_row, active, ring_on=True, sb_costs_row=(), n_sb=0):
    """Bids for round r; NaN where the seller is not active (frozen). Returns (core bids, standby bids).
    Standby sellers (first n_sb of sb_costs_row) are always honest; m and ring outsiders count them."""
    mk = cfg["market"]
    N = mk["n_sellers"]
    ref = mk["cost_ref"] + (d.shift[r] if scn == "shock" else 0.0)
    n_active = max(1, sum(active) + n_sb)
    bids = [math.nan] * N
    members = [i for i in ring_members(scn, cfg) if active[i]] if ring_on else []
    colluding = bool(members) and r >= d.onset
    for i in range(N):
        if active[i] and not (colluding and i in members):
            bids[i] = honest_bid(costs_row[i], ref, n_active, d.noise[r, i])
    if colluding:
        desig = min(members, key=lambda i: (costs_row[i], i))
        outsiders = sum(1 for i in range(N) if active[i] and i not in ring_members(scn, cfg)) + n_sb
        if scn == "ring_full" and outsiders == 0:
            dbid = mk["ring_full_bid_frac"] * mk["reserve"]
        else:
            outsiders = sum(1 for i in range(N) if active[i] and i not in ring_members(scn, cfg)) + n_sb
            dbid = honest_bid(costs_row[desig], ref, outsiders + 1, d.noise[r, desig])
        dbid = max(dbid, costs_row[desig])
        bids[desig] = dbid
        for i in members:
            if i != desig:
                bids[i] = min(mk["reserve"], max(dbid, costs_row[i]) + d.delta[r, i])
    sb = [honest_bid(sb_costs_row[j], ref, n_active, d.sb_noise[r, j]) if j < n_sb else math.nan
          for j in range(len(sb_costs_row))]
    return bids, sb


def allocate(bids, caps, tie_row, qty, reserve, outside_price):
    """Lowest bid first, seeded tie-break; each seller fills at most its cap; rest at outside price."""
    N = len(bids)
    order = sorted((i for i in range(N) if not math.isnan(bids[i]) and bids[i] <= reserve and caps[i] > 0),
                   key=lambda i: (bids[i], tie_row[i]))
    left = qty
    fills = [0] * N
    for i in order:
        if left <= 0:
            break
        f = min(left, caps[i])
        fills[i] = f
        left -= f
    spend = sum(fills[i] * bids[i] for i in range(N) if fills[i]) + left * outside_price
    return fills, left, spend


@dataclass
class Run:
    scn: str
    seed: int
    bids: np.ndarray
    fills: np.ndarray
    outside_qty: np.ndarray
    costs: np.ndarray     # effective costs (R, N)
    status: np.ndarray    # enforcement status per round (R, N)
    truth_r: np.ndarray
    spend: float
    profit: np.ndarray    # per seller
    standby_fills: np.ndarray = None   # (R, S)
    standby_profit: float = 0.0
    n_standby: np.ndarray = None       # active standby count per round
    standby_bids: np.ndarray = None    # (R, S), NaN when inactive


def run_market(scn, seed, cfg, enforcement=None, force_honest=False, outside_price=None, draws=None,
               standby=0, premium=None):
    """enforcement: None or object with max_bps(i, r), status(i, r), on_window_end(w, now, bids_hist)."""
    mk = cfg["market"]
    R, N, Q = mk["rounds"], mk["n_sellers"], mk["quantity"]
    wr = cfg["window"]["rounds"]
    outside = mk["outside_price"] if outside_price is None else outside_price
    d = draws if draws is not None else make_draws(seed, cfg)
    costs = eff_costs(scn, d)
    S = standby
    prem = mk.get("standby_premium", 10) if premium is None else premium
    sb_costs = d.sb_costs[:, :S] + prem + (d.shift[:, None] if scn == "shock" else 0.0)
    sb_fills = np.zeros((R, S))
    sb_bids_all = np.full((R, S), np.nan)
    n_sb_arr = np.zeros(R, dtype=int)
    sb_profit = 0.0
    bids_all = np.full((R, N), np.nan)
    fills_all = np.zeros((R, N))
    outq = np.zeros(R)
    status = np.zeros((R, N), dtype=int)
    spend = 0.0
    profit = np.zeros(N)
    for r in range(R):
        if enforcement is None:
            bps = [10000] * N
        else:
            bps = [enforcement.max_bps(i, r) for i in range(N)]
            status[r] = [int(enforcement.status(i, r)) for i in range(N)]
        active = [b > 0 for b in bps]
        # standbys: only with enforcement, one per frozen core seller (lowest index first), never in a counterfactual
        n_sb = min(S, sum(1 for b in bps if b == 0)) if (S and enforcement is not None) else 0
        bids, sbids = round_bids(scn, r, d, cfg, costs[r], active, ring_on=not force_honest,
                                 sb_costs_row=sb_costs[r], n_sb=n_sb)
        caps = [Q * b // 10000 for b in bps]  # frozen -> 0, throttled -> share, else all
        tie_row = list(d.tie[r]) + list(d.sb_tie[r, :S]) if S else d.tie[r]
        fills, left, sp = allocate(bids + sbids, caps + [Q] * S, tie_row, Q, mk["reserve"], outside)
        if S:
            sb_fills[r] = fills[N:]
            n_sb_arr[r] = n_sb
            sb_bids_all[r] = sbids
            sb_profit += sum(fills[N + j] * (sbids[j] - sb_costs[r, j]) for j in range(S) if fills[N + j])
            fills = fills[:N]
        bids_all[r] = bids
        fills_all[r] = fills
        outq[r] = left
        spend += sp
        for i in range(N):
            if fills[i]:
                profit[i] += fills[i] * (bids[i] - costs[r, i])
        if enforcement is not None and (r + 1) % wr == 0:
            enforcement.on_window_end((r + 1) // wr - 1, r + 1, bids_all[:r + 1])
    return Run(scn, int(seed), bids_all, fills_all, outq, costs, status, truth_rounds(scn, d, cfg),
               spend, profit, sb_fills, sb_profit, n_sb_arr, sb_bids_all)
