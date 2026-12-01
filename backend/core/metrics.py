"""Metriche paper betting. Nessuna martingala: stake sempre fisso."""

def implied_prob(odds):
    return 1.0 / odds

def edge(p_est, odds):
    """Valore atteso per 1 unita': p*odds - 1."""
    return p_est * odds - 1.0

def settle(stake, odds, won):
    return stake * (odds - 1) if won else -stake

def performance(bets, start_bankroll=100.0):
    closed = [b for b in bets if b["status"] in ("won", "lost")]
    if not closed:
        return {"bets": 0, "roi": None, "yield": None, "hit_rate": None, "max_drawdown": 0.0}
    staked = sum(b["stake"] for b in closed)
    pnl = sum(b["pnl"] for b in closed)
    peak = bank = start_bankroll
    dd = 0.0
    for b in closed:
        bank += b["pnl"]
        peak = max(peak, bank)
        dd = max(dd, peak - bank)
    return {"bets": len(closed), "roi": round(pnl / start_bankroll * 100, 2),
            "yield": round(pnl / staked * 100, 2),
            "hit_rate": round(sum(b["status"] == "won" for b in closed) / len(closed) * 100, 2),
            "max_drawdown": round(dd, 2), "pnl": round(pnl, 2)}
