import json
from datetime import date, timedelta

import pytest
from pypdf import PdfReader

from tdg import mrz
from tdg.__main__ import generate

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


def test_past_departure_dates_stay_consistent(tmp_path):
    depart = date(2023, 3, 1)
    m = generate(10, 5, 0.0, tmp_path, "DEL", "DXB", depart)
    for entry in m["passports"]:
        p = json.loads((tmp_path / entry["dir"] / "passport.json").read_text())
        b = json.loads((tmp_path / entry["dir"] / f"booking_{entry['pnr']}.json").read_text())
        assert p["expected_valid"]
        assert date.fromisoformat(p["date_of_issue"]) < date.fromisoformat(b["issued_on"]) < depart
