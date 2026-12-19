# tdg — test document generator

Generates **synthetic** passport images, travel booking PDFs and bank statements for testing OCR, MRZ parsing and document-extraction pipelines. Every output comes with a ground-truth JSON file to assert against.

> **For software testing only.** Passports are an original design marked **SPECIMEN** with no national emblem or official wording. Airlines, hotels and banks are fictional, and every PDF is watermarked **TEST DOCUMENT**. Do not use these files as, or alter them to look like, real identity or travel documents.

## What it generates

For each synthetic traveller:

| File | Contents |
|---|---|
| `<passport_no>-01.png` | Passport data page: ICAO TD3 layout, 300 DPI, two-line MRZ in OCR-B |
| `<passport_no>-02.png` | Address page: parents' and spouse's names, address, file number |
| `passport.json` | All passport fields, both MRZ lines, and the result of each check digit |
| `eticket_<PNR>.pdf` | E-ticket receipt (3 fictional-airline layouts), with a text layer |
| `hotel_<PNR>.pdf` | Hotel confirmation (2 layouts), shared by everyone on the booking |
| `booking_<PNR>.json` | Flights, fares, hotel, and every passenger's ticket and passport numbers |
| `bank_statement.pdf` | Adults only: 3-month savings-account statement from a fictional Indian bank, multi-page, with a text layer |
| `bank_statement.json` | Account details, period, opening/closing balance, totals, and every transaction with its running balance |

The data is realistic:
- **Indian identities**: names, places of birth, and addresses where city, state and pincode agree. Passport offices and file numbers match the address.
- **Groups**: solo travellers, friend groups, and families (shared surname and address, consistent parent and spouse names, children aged 2–17) on a shared PNR.
- **Real routes** from DEL, BOM, BLR, MAA, COK, HYD and CCU to Thailand, Sri Lanka, Bali, Malaysia, Singapore, Vietnam and Dubai, direct or with one connection. Block times are typical for each route, and arrival times are in the correct time zone.
- **Date rules**: adults get 10-year passports and minors 5-year. Each passport is valid for at least 6 months past the return date. Bookings are issued 1–90 days before departure.
- **Fares in INR**, with YQ, YR, K3 (GST), P2 and IN taxes.
- **Bank statements** end between the booking date and departure. They show monthly salary (NEFT), rent, loan EMI, SIP, utility bills, UPI/POS spending, ATM withdrawals and quarterly interest, with Indian digit grouping (`12,34,567.50`). The balance never drops below ₹5,000. The lead passenger's statement includes the airfare and hotel payments, with the PNR in the narration. IFSC codes are in the real format (`ZDTB0123456`), but every bank code starts with `Z`, so none can match a real bank.

## Usage

Tooling is pinned with [mise](https://mise.jdx.dev/) (Python 3.12 and [uv](https://docs.astral.sh/uv/)):

```bash
mise install
mise run generate
```

Without mise, use uv directly: `uv sync && uv run python -m tdg generate`.

It always asks for the trip details:

1. **Destination**: pick from a menu (`SIN · Singapore`, …)
2. **Origin**: only airports with a route to that destination
3. **Departure date**: `YYYY-MM-DD`. Past dates are fine for testing
4. **Number of travellers**

Then it shows a summary and asks `Proceed?`. It needs an interactive terminal and exits with an error otherwise.

| Flag | Default | Meaning |
|---|---|---|
| `--seed` | 42 | Random seed. The same seed and trip give byte-identical output |
| `--error-rate` | 0.0 | Fraction of passports with a deliberate defect, for negative tests |
| `--statement-months` | 3 | Months covered by each bank statement (1–24) |
| `--out` | `out` | Output directory |
| `--db` | `<out>/passports.db` | SQLite record of every passport number already issued |

Passport issue dates are set relative to 91 days before departure, so every passport is issued before its booking, even for past trips.

Each passport gets its own folder, prefixed with the departure date and route. Each run writes a manifest with the same prefix that indexes every file. Runs for different trips can share one `out/`. Every passport number a run issues is recorded in the `--db` SQLite file (table `passports`: number, time, seed, trip). Later runs never reuse a recorded number. If the seed draws one, a new number is drawn in its place. Because of this, rerunning the same trip with the same seed gives new passport numbers, not the same files. To get byte-identical output again, delete the database or point `--db` at a new file. Numbers are recorded only after a run finishes, so a run that fails doesn't use any up.

```
out/
  2027-01-15_COK-SIN_manifest.json
  2027-01-15_COK-SIN_K4612365/
    K4612365-01.png
    K4612365-02.png
    passport.json
    eticket_2FUZNE.pdf
    hotel_2FUZNE.pdf
    booking_2FUZNE.json
    bank_statement.pdf
    bank_statement.json
  2027-01-15_COK-SIN/            # every PNG and PDF from the run, no JSON
    K4612365-01.png
    K4612365-02.png
    eticket_2FUZNE_K4612365.pdf
    hotel_2FUZNE.pdf             # one per booking
    bank_statement_K4612365.pdf
```

The `<date>_<route>/` folder is for testing bulk uploads. It is deleted and rebuilt on every run of the same trip, so don't keep your own files in it.

### Negative test cases

With `--error-rate`, some passports get one injected defect, recorded in `passport.json`:

- **`check_digit`**: one MRZ check digit is wrong (passport number, DOB, expiry or composite). `mrz_valid` is `false`.
- **`validity_under_6_months`**: the MRZ is valid, but the passport expires less than 6 months after the trip. `validity_ok` is `false`.

`expected_valid` is `true` only when the passport has neither defect.

## Tests

```bash
mise run test        # or: uv run pytest -q
```

The tests check the MRZ check digits against ICAO's published example, that each MRZ matches its JSON, the 6-month validity rule, that the PNR, names and passport numbers appear in each PDF's text layer, that each bank statement's running balance, totals and period add up and appear in its PDF, that output is reproducible, and that error injection works.

## Project layout

```
tdg/
  data.py       cities/pincodes, passport offices, airports, routes, airlines, hotels, banks
  generate.py   identities, families, passports, flights, hotels, bank statements (ground truth)
  mrz.py        ICAO 9303 TD3 MRZ build + validate
  passport.py   passport page rendering (Pillow)
  pdfs.py       e-ticket, hotel and bank statement PDF rendering (ReportLab)
  __main__.py   CLI
  fonts/OCRB.otf
tests/
```

## Notes and limitations

- Passport page text uses Arial on macOS and falls back to DejaVu Sans, or Pillow's default font, elsewhere.
- Pincodes are drawn from each city's real range, but not every number in the range exists.
- Block times are approximate. Flight numbers, ticket numbers, PNRs and hotels are invented.
- The airline codes (`SF`, `MZ`, `C7`) may coincide with real IATA codes. They carry no real branding.

## Credits

The OCR-B font (`tdg/fonts/OCRB.otf`) is from the [ocr-b-outline](https://ctan.org/pkg/ocr-b-outline) package by Z. Wagner, based on METAFONT sources by Norbert Schwarz. It is free to use, modify and distribute without limitation.
