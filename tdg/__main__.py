"""CLI: python -m tdg generate [--seed 42] [--error-rate 0.0] [--statement-months 3] [--out ./out] [--db out/passports.db]

Destination, origin, departure date and traveller count are always asked interactively.
"""
import argparse
import json
import random
import shutil
import sys
from datetime import date, timedelta
from pathlib import Path

from . import passport, pdfs
from .data import AIRPORTS, ROUTES
from .generate import Generator, age_on, bank_statement, pax_counts
from .registry import Registry

# Bookings are issued 1-90 days before departure; anchoring the reference date just before
# that keeps every passport issued before its booking, for past or future departures.
REF_OFFSET = timedelta(days=91)


def generate(count: int, seed: int, error_rate: float, out: Path,
             origin: str, dest: str, depart: date, statement_months: int = 3, db: Path | None = None) -> dict:
    """With `db`, passport numbers recorded there by earlier runs are redrawn, and this run's are added."""
    registry = Registry(db) if db else None
    try:
        return _generate(count, seed, error_rate, out, origin, dest, depart, statement_months, registry)
    finally:
        if registry:
            registry.close()


def _generate(count, seed, error_rate, out, origin, dest, depart, statement_months, registry) -> dict:
    ref_date = depart - REF_OFFSET
    prefix = f"{depart.isoformat()}_{origin}-{dest}"
    g = Generator(seed, ref_date, error_rate, origin, dest, depart,
                  taken_passports=registry.used() if registry else frozenset())
    batch = out / prefix  # flat folder of every PNG/PDF in this run, for bulk uploads
    if batch.exists():  # drop files from an earlier run of the same trip
        shutil.rmtree(batch)
    batch.mkdir(parents=True)
    manifest = {"seed": seed, "ref_date": ref_date.isoformat(), "error_rate": error_rate,
                "origin": origin, "dest": dest, "depart": depart.isoformat(), "statement_months": statement_months,
                "test_documents": True, "batch_dir": prefix, "passports": [], "bookings": []}
    for i, size in enumerate(pax_counts(count, random.Random(seed))):
        b, passports = g.booking(size)
        pnr = b["pnr"]
        first_dir = None
        for k, (p, pax) in enumerate(zip(passports, b["passengers"])):
            dirname = f"{prefix}_{p['passport_no']}"
            d = out / dirname
            d.mkdir(exist_ok=True)
            p["booking_pnr"] = pnr
            passport.data_page(p, d / f"{p['passport_no']}-01.png", seed + i * 10)
            passport.address_page(p, d / f"{p['passport_no']}-02.png", seed + i * 10)
            (d / "passport.json").write_text(json.dumps(p, indent=2))
            pdfs.eticket(b, pax, d / f"eticket_{pnr}.pdf")
            if first_dir is None:
                pdfs.hotel(b, d / f"hotel_{pnr}.pdf", layout=i % 2)
                first_dir = d
            else:
                shutil.copy(first_dir / f"hotel_{pnr}.pdf", d / f"hotel_{pnr}.pdf")
            (d / f"booking_{pnr}.json").write_text(json.dumps(b, indent=2))
            adult = age_on(date.fromisoformat(p["date_of_birth"]), depart) >= 18
            if adult:  # the lead passenger (always an adult) pays for the trip
                s = bank_statement(p, pax, b, payer=k == 0, months=statement_months, seed=seed)
                pdfs.bank_statement(s, d / "bank_statement.pdf")
                (d / "bank_statement.json").write_text(json.dumps(s, indent=2))
                shutil.copy(d / "bank_statement.pdf", batch / f"bank_statement_{p['passport_no']}.pdf")
            for page in ("01", "02"):
                shutil.copy(d / f"{p['passport_no']}-{page}.png", batch)
            # A group shares one PNR, so e-tickets need the passport number to stay unique.
            shutil.copy(d / f"eticket_{pnr}.pdf", batch / f"eticket_{pnr}_{p['passport_no']}.pdf")
            shutil.copy(d / f"hotel_{pnr}.pdf", batch)  # same file for the whole booking
            manifest["passports"].append({"passport_no": p["passport_no"], "dir": dirname,
                                          "pnr": pnr, "expected_valid": p["expected_valid"],
                                          "bank_statement": adult})
        manifest["bookings"].append({"pnr": pnr, "passports": [p["passport_no"] for p in passports],
                                     "airline": b["airline"]["name"], "group_type": b["group_type"]})
    manifest["file"] = f"{prefix}_manifest.json"
    (out / manifest["file"]).write_text(json.dumps(manifest, indent=2))
    if registry:  # only once every file is written, so a failed run doesn't burn numbers
        registry.add([e["passport_no"] for e in manifest["passports"]], seed, prefix)
    return manifest


def _ask(question):
    """Run a questionary prompt; Ctrl-C / Esc returns None, which aborts."""
    answer = question.ask()
    if answer is None:
        sys.exit("Aborted.")
    return answer


def _valid_date(s: str):
    try:
        date.fromisoformat(s.strip())
        return True
    except ValueError:
        return "Enter a date as YYYY-MM-DD"


def _valid_count(s: str):
    return s.strip().isdigit() and int(s) >= 1 or "Enter a whole number of 1 or more"


def prompt_trip() -> tuple[str, str, date, int]:
    import questionary
    label = lambda code: f"{code} · {AIRPORTS[code][1]}"
    dest = _ask(questionary.select("Destination:", choices=[
        questionary.Choice(label(c), value=c) for c in ROUTES]))
    origin = _ask(questionary.select("Origin:", choices=[
        questionary.Choice(label(c), value=c) for c in sorted({o for o, _ in ROUTES[dest]})]))
    depart = date.fromisoformat(_ask(questionary.text("Departure date (YYYY-MM-DD):", validate=_valid_date)).strip())
    count = int(_ask(questionary.text("Number of travellers:", validate=_valid_count)))
    return origin, dest, depart, count


def main():
    ap = argparse.ArgumentParser(prog="tdg", description="Generate SPECIMEN passports and TEST travel bookings.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    gp = sub.add_parser("generate", help="asks for destination, origin, departure date and traveller count")
    gp.add_argument("--seed", type=int, default=42)
    gp.add_argument("--error-rate", type=float, default=0.0, help="fraction of passports with an injected defect")
    gp.add_argument("--statement-months", type=int, default=3, help="months covered by each bank statement")
    gp.add_argument("--out", type=Path, default=Path("out"))
    gp.add_argument("--db", type=Path, help="SQLite record of passport numbers already used (default: <out>/passports.db)")
    a = ap.parse_args()
    a.db = a.db or a.out / "passports.db"
    if not 0 <= a.error_rate <= 1:
        ap.error("--error-rate must be in [0, 1]")
    if not 1 <= a.statement_months <= 24:
        ap.error("--statement-months must be between 1 and 24")
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        ap.error("needs an interactive terminal to ask for the trip details")

    import questionary
    origin, dest, depart, count = prompt_trip()
    prefix = f"{depart.isoformat()}_{origin}-{dest}"
    print(f"\n  {count} traveller{'s' * (count != 1)}, {origin} → {dest}, depart {depart.isoformat()}, "
          f"seed {a.seed}, error-rate {a.error_rate}, {a.statement_months}-month bank statements, used passports in {a.db}\n  → {a.out}/{prefix}_<passport_no>/\n  → {a.out}/{prefix}/ (all files together)\n")
    if not _ask(questionary.confirm("Proceed?", default=True)):
        sys.exit("Aborted.")
    m = generate(count, a.seed, a.error_rate, a.out, origin, dest, depart, a.statement_months, a.db)
    print(f"Wrote {len(m['passports'])} passports in {len(m['bookings'])} bookings to {a.out}/ "
          f"(manifest {m['file']})")


if __name__ == "__main__":
    main()
