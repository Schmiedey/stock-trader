"""Option marking and ledger-integrity tests (v4.0.3)."""
import json, shutil, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from zero_dte_scalper.src import tracker as T
from zero_dte_scalper.src.greeks import black_scholes_price as bs


def test_implied_vol_round_trip():
    tte = T.tte_at("2026-11-19 14:00:00 EST")
    iv = T.implied_vol(1.94, 649.66, 649.0, tte, "put")
    assert abs(bs(649.66, 649.0, tte, iv, option_type="put") - 1.94) < 0.005


def test_nov19_put_marks_near_intrinsic_not_31_dollars():
    """The bug: entry 1.94 at spot 649.66 was marked 31.56 at 15:50 with spot 646.58 (intrinsic 2.42)."""
    tte_e, tte_x = T.tte_at("2026-11-19 14:00:00 EST"), T.tte_at("2026-11-19 15:50:00 EST")
    iv = T.implied_vol(1.94, 649.66, 649.0, tte_e, "put")
    px = bs(646.58, 649.0, tte_x, iv, option_type="put")
    assert 2.42 <= px < 3.5


def _ledger(tmp_path, monkeypatch, records):
    f = tmp_path / "trade_history.json"
    f.write_text(json.dumps(records))
    monkeypatch.setattr(T, "TRADE_HISTORY_FILE", f)
    return f


def test_remark_fixes_inflated_exit_and_drops_duplicates(tmp_path, monkeypatch):
    base = dict(id="a", symbol="QQQ", action="PUT", strike=649.0, entry_price=1.94, entry_spot_price=649.66,
                entry_timestamp="2026-11-19 14:00:00 EST", exit_timestamp="2026-11-19 15:50:00 EST",
                exit_price=31.56, exit_spot_price=646.58, quantity_closed=1, realized_pnl_usd=2962.0)
    old = dict(base, id="z", entry_timestamp="2026-11-01 10:00:00 EST", realized_pnl_usd=-5.0)
    f = _ledger(tmp_path, monkeypatch, [old, base, dict(base, exit_timestamp="2026-11-19 15:50:08 EST")])
    assert T.remark_momentum_history() == 2
    h = json.loads(f.read_text())
    assert len(h) == 2 and h[0] == old                       # pre-momentum records untouched
    r = h[1]
    assert r["orig_realized_pnl_usd"] == 2962.0 and r["remarked"]
    assert 2.3 <= r["exit_price"] < 3.5 and r["realized_pnl_usd"] < 200
    assert T.remark_momentum_history() == 0                   # idempotent


def test_dashboard_marking_does_not_resurrect_closed_position(tmp_path, monkeypatch):
    f = tmp_path / "active.json"
    f.write_text("[]")
    monkeypatch.setattr(T, "ACTIVE_POSITIONS_FILE", f)
    monkeypatch.setattr(T, "load_active_positions", lambda: json.loads(f.read_text()))
    assert T.update_active_positions_quotes(save=False) == []


def test_reprice_delayed_charges_theta_and_moves_with_spot(monkeypatch):
    import zero_dte_scalper.runner as R
    from zero_dte_scalper.src import market_data as MD
    t_now = 90 * 60 / 3600 / T.TRADING_YEAR_HOURS          # 14:30 -> 90 min left
    monkeypatch.setattr(MD, "calculate_time_to_expiration_years", lambda exp: t_now)
    c = {"strike": 650.0, "bid": 2.00, "ask": 2.04}
    q = "2026-11-20T14:15:00"                                # quote 15 min older: 105 min left
    same = R.reprice_delayed(c, "PUT", 650.0, 650.0, q, "2026-11-20")
    assert 1.80 < same < 2.04                                # 15 min of decay, plus half spread
    lower = R.reprice_delayed(c, "PUT", 650.0, 648.0, q, "2026-11-20")
    assert lower > same + 0.8                                # put gains about delta x $2
    assert R.reprice_delayed({"strike": 650.0, "bid": 0, "ask": 0}, "PUT", 650, 650, q, "2026-11-20") is None


def test_moneyness_selection_uses_current_spot():
    from zero_dte_scalper.src.options_selector import select_best_contract
    mk = lambda k, d: {"contract_symbol": f"P{k}", "strike": float(k), "bid": 1.0, "ask": 1.04, "spread": 0.04,
                       "last_price": 1.02, "delta": d, "volume": 1000, "open_interest": 100, "iv": 0.3}
    chain = {"spot_price": 655.0, "expiration": "2026-11-20", "is_true_0dte": True, "calls": [mk(650, 0.5)],
             "puts": [mk(k, -0.5) for k in range(645, 660)]}
    rec = select_best_contract("QQQ", "PUT", chain, {"target_moneyness_pct": 0.5}, spot=650.0)
    assert rec["contract"]["strike"] == 653.0                # 650 x 1.005 = 653.25, not based on stale 655


def test_moneyness_selection_skips_wide_spread_strike():
    from zero_dte_scalper.src.options_selector import select_best_contract
    mk = lambda k, spr: {"contract_symbol": f"P{k}", "strike": float(k), "bid": 1.0, "ask": 1.0 + spr, "spread": spr,
                         "last_price": 1.02, "delta": -0.6, "volume": 1000, "open_interest": 100, "iv": 0.3}
    chain = {"spot_price": 650.0, "expiration": "2026-11-20", "is_true_0dte": True, "calls": [mk(650, 0.03)],
             "puts": [mk(652, 0.03), mk(653, 1.10), mk(654, 0.03)]}
    rec = select_best_contract("QQQ", "PUT", chain, {"target_moneyness_pct": 0.5, "max_bid_ask_spread_usd": 0.08}, spot=650.0)
    assert rec["contract"]["strike"] in (652.0, 654.0)


def test_selector_flags_synthetic_chain():
    from zero_dte_scalper.src.options_selector import select_best_contract
    p = {"contract_symbol": "P650", "strike": 650.0, "bid": 1.0, "ask": 1.04, "spread": 0.04, "last_price": 1.02,
         "delta": -0.5, "volume": 1, "open_interest": 1, "iv": 0.3}
    chain = {"spot_price": 650.0, "expiration": "2026-11-20", "is_true_0dte": True, "synthetic": True,
             "calls": [dict(p, contract_symbol="C650", delta=0.5)], "puts": [p]}
    assert select_best_contract("QQQ", "PUT", chain, {})["chain_synthetic"] is True


def test_remark_leaves_fixed_era_trades_alone_and_restores_them(tmp_path, monkeypatch):
    rec = dict(id="n", symbol="QQQ", action="PUT", strike=618.0, entry_price=3.85, entry_spot_price=616.0,
               entry_timestamp="2026-11-21 14:30:10 EST", exit_timestamp="2026-11-21 15:50:04 EST", exit_price=4.29,
               exit_spot_price=615.0, quantity_closed=1, realized_pnl_usd=44.0)
    f = _ledger(tmp_path, monkeypatch, [rec])
    assert T.remark_momentum_history() == 0
    assert json.loads(f.read_text())[0]["realized_pnl_usd"] == 44.0
    hurt = dict(rec, exit_price=4.2, realized_pnl_usd=35.0, orig_exit_price=4.29, orig_realized_pnl_usd=44.0, remarked="x")
    f.write_text(json.dumps([hurt]))
    assert T.remark_momentum_history() == 1
    r = json.loads(f.read_text())[0]
    assert r["exit_price"] == 4.29 and r["realized_pnl_usd"] == 44.0 and "remarked" not in r


# ---- v4.2: momentum traded in shares ----
from zero_dte_scalper.src.exits import decide_exit


def _positions(tmp_path, monkeypatch):
    monkeypatch.setattr(T, "ACTIVE_POSITIONS_FILE", tmp_path / "active_positions.json")
    monkeypatch.setattr(T, "TRADE_HISTORY_FILE", tmp_path / "trade_history.json")
    (tmp_path / "active_positions.json").write_text("[]")
    (tmp_path / "trade_history.json").write_text("[]")


def _open_shares(side, entry=650.0, qty=38):
    return T.open_position(symbol="QQQ", action="CALL" if side > 0 else "PUT", contract_symbol="QQQ X",
                           strike=None, expiration="2026-12-07", entry_price=entry, quantity=qty,
                           stop_loss_price=0, tp1_price=0, tp2_price=0, entry_spot_price=entry,
                           instrument="SHARES", side=side, multiplier=1.0)


def test_share_fill_charges_cost_both_ways():
    assert T.share_fill(650.0, 1, 0.5, opening=True) == 650.03     # buy a bit above
    assert T.share_fill(650.0, 1, 0.5, opening=False) == 649.97    # sell a bit below
    assert T.share_fill(650.0, -1, 0.5, opening=True) == 649.97    # short a bit below
    assert T.share_fill(650.0, -1, 0.5, opening=False) == 650.03   # cover a bit above


def test_short_shares_profit_when_price_falls(tmp_path, monkeypatch):
    _positions(tmp_path, monkeypatch)
    pos = _open_shares(-1)
    T.mark_shares(pos, 645.0)
    assert pos["unrealized_pnl_usd"] == 190.0 and pos["unrealized_pnl_pct"] > 0
    rec = T.close_position(pos["id"], exit_price=645.0, reason="MOMENTUM_EXIT")
    assert rec["realized_pnl_usd"] == 190.0 and rec["instrument"] == "SHARES" and rec["side"] == -1


def test_long_shares_pnl_has_no_option_multiplier(tmp_path, monkeypatch):
    _positions(tmp_path, monkeypatch)
    pos = _open_shares(1)
    rec = T.close_position(pos["id"], exit_price=649.0, reason="MOMENTUM_EXIT")
    assert rec["realized_pnl_usd"] == -38.0


def test_option_records_keep_x100_pnl(tmp_path, monkeypatch):
    _positions(tmp_path, monkeypatch)
    pos = T.open_position(symbol="QQQ", action="PUT", contract_symbol="QQQ P", strike=650.0, expiration="2026-12-07",
                          entry_price=2.00, quantity=1, stop_loss_price=0.1, tp1_price=3, tp2_price=4)
    assert T.close_position(pos["id"], exit_price=2.50)["realized_pnl_usd"] == 50.0


def test_shares_ignore_option_premium_rules_but_go_flat_at_close():
    cfg = {"stop_loss_pct": 0.2, "take_profit_1_pct": 0.3, "take_profit_2_pct": 0.8, "max_hold_time_minutes": 20}
    pos = dict(id="s", symbol="QQQ", action="PUT", instrument="SHARES", side=-1, entry_price=650.0,
               current_price=700.0, current_quantity=38, elapsed_minutes=300, unrealized_pnl_pct=-7.7)
    assert decide_exit(pos, cfg, "PRIME_MORNING")["action"] is None       # no TP2/stagnation on a short
    assert decide_exit(pos, cfg, "MANDATORY_FLAT")["action"]["tag"] == "EOD"


def test_leftover_shares_close_at_next_open_but_not_before(tmp_path, monkeypatch):
    import zero_dte_scalper.runner as R
    _positions(tmp_path, monkeypatch)
    pos = _open_shares(1)
    monkeypatch.setattr(R, "update_active_positions_quotes", T.load_active_positions)
    monkeypatch.setattr(R, "momentum_exit", lambda *a, **k: None)
    monkeypatch.setattr(R, "log", lambda *a: None)
    daemon = R.ZeroDteScalperDaemon()

    def run(phase, is_open):
        monkeypatch.setattr(R, "get_market_session_state", lambda cfg: {"session_phase": phase, "is_market_open": is_open})
        daemon.manage_active_positions()
        return len(T.load_active_positions())

    assert run("OPENING_VOLATILITY", True) == 1      # opened today: keep holding
    pos["entry_date"] = "2026-12-04"
    T.save_active_positions([pos])
    assert run("WEEKEND", False) == 1                # no fills while the market is closed
    assert run("PRE_MARKET", False) == 1
    assert run("OPENING_VOLATILITY", True) == 0
