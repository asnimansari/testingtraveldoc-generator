import json
from datetime import date, timedelta

import pytest
from pypdf import PdfReader

from tdg import mrz
from tdg.__main__ import generate
from tdg.generate import age_on
from tdg.registry import Registry

DEPART = date(2027, 1, 15)
TRIP = ("COK", "SIN", DEPART)


def test_icao_specimen_check_digits():
    # ICAO 9303 Part 4 TD3 example
    line2 = "L898902C36UTO7408122F1204159ZE184226B<<<<<10"
    assert all(mrz.validate(line2).values())


@pytest.fixture(scope="module")
def clean(tmp_path_factory):
    out = tmp_path_factory.mktemp("clean")
    return out, generate(12, 7, 0.0, out, *TRIP)


def test_passports_match_mrz_and_rules(clean):
    out, m = clean
    assert len(m["passports"]) == 12
    for entry in m["passports"]:
        p = json.loads((out / entry["dir"] / "passport.json").read_text())
        l1, l2 = p["mrz"]["line1"], p["mrz"]["line2"]
        assert len(l1) == len(l2) == 44 and p["expected_valid"]
        assert all(mrz.validate(l2).values())
        assert l2[:9].rstrip("<") == p["passport_no"]
        assert l2[13:19] == date.fromisoformat(p["date_of_birth"]).strftime("%y%m%d")
        assert l2[21:27] == date.fromisoformat(p["date_of_expiry"]).strftime("%y%m%d")
        assert l1.startswith(f"P<IND{p['surname']}<<")
        b = json.loads((out / entry["dir"] / f"booking_{entry['pnr']}.json").read_text())
        end = date.fromisoformat((b["inbound"] or b["outbound"])[-1]["arrival_local"][:10])
        assert date.fromisoformat(p["date_of_expiry"]) >= end + timedelta(days=183)
        assert p["passport_no"] in [x["passport_no"] for x in b["passengers"]]
        for f in (f"{entry['passport_no']}-01.png", f"{entry['passport_no']}-02.png", f"eticket_{entry['pnr']}.pdf", f"hotel_{entry['pnr']}.pdf"):
            assert (out / entry["dir"] / f).exists()


def test_pdf_text_layer(clean):
    out, m = clean
    for entry in m["passports"]:
        d = out / entry["dir"]
        p = json.loads((d / "passport.json").read_text())
        ticket = PdfReader(d / f"eticket_{entry['pnr']}.pdf").pages[0].extract_text()
        hotel = PdfReader(d / f"hotel_{entry['pnr']}.pdf").pages[0].extract_text()
        assert entry["pnr"] in ticket and p["surname"] in ticket and p["passport_no"] in ticket
        assert p["surname"] in hotel and "TEST DOCUMENT" in hotel


def test_deterministic(tmp_path):
    generate(5, 3, 0.3, tmp_path / "a", *TRIP)
    generate(5, 3, 0.3, tmp_path / "b", *TRIP)
    for f in (tmp_path / "a").rglob("*.*"):
        assert f.read_bytes() == (tmp_path / "b" / f.relative_to(tmp_path / "a")).read_bytes(), f


def test_error_injection(tmp_path):
    m = generate(20, 11, 1.0, tmp_path, *TRIP)
    for entry in m["passports"]:
        p = json.loads((tmp_path / entry["dir"] / "passport.json").read_text())
        assert not p["expected_valid"] and p["injected_errors"]
        kind = p["injected_errors"][0]["type"]
        assert (not p["mrz_valid"]) if kind == "check_digit" else (p["mrz_valid"] and not p["validity_ok"])


def test_folders_prefixed_by_date_and_route(clean):
    out, m = clean
    assert m["file"] == "2027-01-15_COK-SIN_manifest.json" and (out / m["file"]).exists()
    for entry in m["passports"]:
        assert entry["dir"] == f"2027-01-15_COK-SIN_{entry['passport_no']}"
        b = json.loads((out / entry["dir"] / f"booking_{entry['pnr']}.json").read_text())
        assert b["outbound"][0]["from"] == "COK" and b["outbound"][-1]["to"] == "SIN"
        assert b["outbound"][0]["departure_local"].startswith("2027-01-15")


def test_batch_folder_has_every_file_without_json(tmp_path):
    batch = tmp_path / "2027-01-15_COK-SIN"
    generate(3, 1, 0.0, tmp_path, *TRIP)
    m = generate(12, 7, 0.0, tmp_path, *TRIP)  # rerun must not leave the first run's files behind
    assert m["batch_dir"] == batch.name
    expected = {}
    for e in m["passports"]:
        d, no, pnr = tmp_path / e["dir"], e["passport_no"], e["pnr"]
        expected |= {f"{no}-01.png": d / f"{no}-01.png", f"{no}-02.png": d / f"{no}-02.png",
                     f"eticket_{pnr}_{no}.pdf": d / f"eticket_{pnr}.pdf", f"hotel_{pnr}.pdf": d / f"hotel_{pnr}.pdf"}
        if e["bank_statement"]:
            expected[f"bank_statement_{no}.pdf"] = d / "bank_statement.pdf"
    assert {f.name for f in batch.iterdir()} == set(expected)
    for name, src in expected.items():
        assert (batch / name).read_bytes() == src.read_bytes(), name


def test_past_departure_dates_stay_consistent(tmp_path):
    depart = date(2023, 3, 1)
    m = generate(10, 5, 0.0, tmp_path, "DEL", "DXB", depart)
    for entry in m["passports"]:
        p = json.loads((tmp_path / entry["dir"] / "passport.json").read_text())
        b = json.loads((tmp_path / entry["dir"] / f"booking_{entry['pnr']}.json").read_text())
        assert p["expected_valid"]
        assert date.fromisoformat(p["date_of_issue"]) < date.fromisoformat(b["issued_on"]) < depart


def test_bank_statements(clean):
    from tdg.generate import add_months
    from tdg.pdfs import inr
    out, m = clean
    with_stmt = [e for e in m["passports"] if e["bank_statement"]]
    assert with_stmt
    for entry in m["passports"]:
        d = out / entry["dir"]
        p = json.loads((d / "passport.json").read_text())
        assert (d / "bank_statement.json").exists() == entry["bank_statement"]
        assert entry["bank_statement"] == (age_on(date.fromisoformat(p["date_of_birth"]), DEPART) >= 18)
        if not entry["bank_statement"]:
            continue
        s = json.loads((d / "bank_statement.json").read_text())
        b = json.loads((d / f"booking_{entry['pnr']}.json").read_text())
        start, end = date.fromisoformat(s["period_start"]), date.fromisoformat(s["period_end"])
        assert start == add_months(end, -3) + timedelta(days=1)
        assert date.fromisoformat(b["issued_on"]) <= end < DEPART
        assert s["bank"]["ifsc"][:4].startswith("Z") and s["bank"]["ifsc"][4] == "0" and len(s["bank"]["ifsc"]) == 11
        bal = s["opening_balance"]
        for t in s["transactions"]:
            assert start <= date.fromisoformat(t["date"]) <= end
            assert bool(t["debit"]) != bool(t["credit"])
            bal = round(bal + t["credit"] - t["debit"], 2)
            assert abs(bal - t["balance"]) < 0.005 and bal >= 5000
        assert abs(s["closing_balance"] - (s["opening_balance"] + s["total_credits"] - s["total_debits"])) < 0.01
        assert sum("SALARY" in t["narration"] for t in s["transactions"]) >= 2
        if s["pays_for_booking"]:
            assert any(b["pnr"] in t["narration"] and t["debit"] == b["total_fare_inr"] for t in s["transactions"])
        reader = PdfReader(d / "bank_statement.pdf")
        text = "".join(pg.extract_text() for pg in reader.pages)
        assert len(reader.pages) >= 2
        for needle in (s["account_no"], p["surname"], s["bank"]["ifsc"], inr(s["closing_balance"]), "TEST DOCUMENT"):
            assert needle in text, needle


def test_inr_grouping():
    from tdg.pdfs import inr
    assert inr(1234567.5) == "12,34,567.50" and inr(12345) == "12,345.00" and inr(999) == "999.00"


def test_registry_never_reuses_passport_numbers(tmp_path):
    db = tmp_path / "passports.db"
    first = {e["passport_no"] for e in generate(6, 9, 0.0, tmp_path / "a", *TRIP, db=db)["passports"]}
    # Same seed and trip would normally repeat every number; the registry forces new ones.
    m = generate(6, 9, 0.0, tmp_path / "b", *TRIP, db=db)
    second = {e["passport_no"] for e in m["passports"]}
    assert len(second) == 6 and not first & second
    for e in m["passports"]:
        p = json.loads((tmp_path / "b" / e["dir"] / "passport.json").read_text())
        assert p["expected_valid"] and p["mrz"]["line2"][:9].rstrip("<") == p["passport_no"]
    assert Registry(db).used() == first | second
