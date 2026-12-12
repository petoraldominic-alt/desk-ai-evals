"""deskai intake CLI. No API calls: --ticket is offline, and the model path is stubbed."""
import json

import pytest

from deskai import cli

TICKET = {"status": "ok", "clarifications": [], "notes": "",
          "orders": [{"action": "NEW", "instrument": "700 HK", "side": "BUY", "quantity": 200000,
                      "order_type": "LIMIT", "limit_price": 380}]}


def run(capsys, *argv):
    code = cli.main(list(argv))
    return code, capsys.readouterr().out


@pytest.fixture
def ticket_file(tmp_path):
    def write(ticket):
        p = tmp_path / "t.json"
        p.write_text(json.dumps(ticket))
        return str(p)
    return write


def test_offline_ticket_passes(capsys, ticket_file):
    code, out = run(capsys, "intake", "Buy 200k 700 HK limit 380", "--ticket", ticket_file(TICKET))
    assert code == 0 and "PASSED, 1 order would be sent" in out and "no API call" in out


def test_offline_fat_finger_is_rejected(capsys, ticket_file):
    bad = json.loads(json.dumps(TICKET))
    bad["orders"][0]["limit_price"] = 3800
    code, out = run(capsys, "intake", "Buy 200k 700 HK limit 3800", "--ticket", ticket_file(bad))
    assert code == 2 and "REJECTED" in out and "outside the daily band" in out
    assert "Question to PM: Can you confirm the limit price?" in out


def test_json_output(capsys, ticket_file):
    code, out = run(capsys, "intake", "Buy 200k 700 HK limit 380", "--ticket", ticket_file(TICKET), "--json")
    d = json.loads(out)
    assert code == 0 and d["sent"] is True and d["validator_problems"] == [] and d["ticket"]["orders"]


def test_band_pct_option(capsys, ticket_file):
    # 380 is 1.3% above the synthetic reference price of 375: passes at 10%, fails at 1%
    code, _ = run(capsys, "intake", "Buy 200k 700 HK limit 380", "--ticket", ticket_file(TICKET), "--band-pct", "1")
    assert code == 2


def test_ticket_from_stdin(capsys, monkeypatch):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(TICKET)))
    code, _ = run(capsys, "intake", "Buy 200k 700 HK limit 380", "--ticket", "-")
    assert code == 0


def test_built_database_file(capsys, ticket_file, tmp_path):
    from deskai.db.build import build
    db = str(tmp_path / "desk.duckdb")
    build(db).close()
    code, _ = run(capsys, "intake", "Buy 200k 700 HK limit 380", "--ticket", ticket_file(TICKET), "--db", db)
    assert code == 0


def test_model_path_is_stubbed_and_validated(capsys, monkeypatch):
    calls = []

    def fake_call(prompt, model, max_tokens, fmt):
        calls.append((prompt, model))
        bad = json.loads(json.dumps(TICKET))
        bad["orders"][0]["quantity"] = 200050          # odd lot: 700 HK trades in 100s
        return {"content": [{"type": "text", "text": json.dumps(bad)}], "usage": {}}

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-key")
    monkeypatch.setattr("deskai.intake.llm.call_model", fake_call)
    code, out = run(capsys, "intake", "Buy 200,050 700 HK limit 380", "--model", "haiku")
    assert code == 2 and "whole number of 100-share lots" in out and "from haiku" in out
    assert len(calls) == 1 and calls[0][1] == "claude-haiku-5-5" and "Buy 200,050 700 HK limit 380" in calls[0][0]


def test_no_api_key_gives_a_clear_message(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="ANTHROPIC_API_KEY is not set"):
        cli.main(["intake", "Buy 200k 700 HK"])


def test_bad_ticket_json(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text("{not json")
    with pytest.raises(SystemExit, match="not valid JSON"):
        cli.main(["intake", "x", "--ticket", str(p)])


# --- execute and tca (offline: SYNTHETIC market, no API calls) ---

VWAP_TICKET = {"status": "ok", "clarifications": [], "notes": "",
               "orders": [{"action": "NEW", "instrument": "700 HK", "side": "BUY", "quantity": 200000,
                           "algo": "VWAP", "max_participation_pct": 10}]}


def test_execute_then_tca(capsys, ticket_file, tmp_path):
    db = str(tmp_path / "desk.duckdb")
    f = ticket_file(VWAP_TICKET)
    for broker in ("Broker A", "Broker D"):
        code, out = run(capsys, "execute", "Buy 200k 700 HK VWAP, max 10% of volume", "--ticket", f,
                        "--broker", broker, "--db", db)
        assert code == 0 and "filled 200,000 (100%)" in out and "-0.0" not in out
    code, out = run(capsys, "tca", "--db", db)
    assert code == 0 and "Broker A" in out and "Broker D" in out and "too few orders to rank" in out
    code, out = run(capsys, "tca", "--db", db, "--json")
    d = json.loads(out)
    assert len(d["orders"]) == 2 and {g["group"] for g in d["ranking"]} == {"Broker A", "Broker D"}


def test_execute_refuses_a_rejected_ticket(capsys, ticket_file, tmp_path):
    bad = json.loads(json.dumps(TICKET))
    bad["orders"][0]["limit_price"] = 3750
    code, out = run(capsys, "execute", "Buy 200k 700 HK limit 3750", "--ticket", ticket_file(bad),
                    "--db", str(tmp_path / "desk.duckdb"))
    assert code == 2 and "Not executed" in out and "Can you confirm the limit price?" in out


def test_tca_with_no_orders(capsys, tmp_path):
    code, out = run(capsys, "tca", "--db", str(tmp_path / "empty.duckdb"))
    assert code == 1 and "No orders" in out


def test_recon_clean_then_finds_a_planted_break(capsys, ticket_file, tmp_path):
    import duckdb
    db = str(tmp_path / "desk.duckdb")
    f = ticket_file(VWAP_TICKET)
    code, _ = run(capsys, "execute", "Buy 200k 700 HK VWAP, max 10% of volume", "--ticket", f,
                  "--broker", "Broker B", "--db", db, "--date", "2027-02-04")
    assert code == 0
    code, out = run(capsys, "recon", "--date", "2027-02-04", "--db", db)
    assert code == 0 and "1 orders reconciled" in out and "No breaks." in out
    con = duckdb.connect(db)
    con.execute("UPDATE broker_confirms SET settlement_date = '2027-02-08'")   # ignores HK's 8-9 Feb holidays
    con.close()
    code, out = run(capsys, "recon", "--date", "2027-02-04", "--db", db, "--json")
    b = json.loads(out)["breaks"]
    assert [(x["break_type"], x["broker_value"], x["correct_value"], x["recipient"]) for x in b] == \
        [("settlement_date", "2027-02-08", "2027-02-10", "broker_middle_office")]


def test_recon_with_no_orders(capsys, tmp_path):
    code, out = run(capsys, "recon", "--date", "2027-02-04", "--db", str(tmp_path / "empty.duckdb"))
    assert code == 1 and "No filled orders" in out
