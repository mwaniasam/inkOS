# inkOS

Order intake, automatic quoting, cyber cafe services, and shop operations for a campus print and digital services business. Built to run on one Ubuntu machine with a GPU.

**Status:** Core is tested and verified. 49 automated tests passing. All CLI commands operational.

---

## Overview

inkOS automates the end-to-end workflow of a campus print and cyber cafe business. A student sends a PDF to your WhatsApp number. Within seconds, they receive an exact price, a breakdown of which specific pages are colour, an estimated turnaround time, and payment instructions. No manual intervention required.

The system also handles CV and cover letter generation using a local AI model, passport photo processing, and intake for government services such as KRA PIN registration, eCitizen applications, and HELB loan applications.

---

## Architecture

```
       WhatsApp (student)
              |
        bot/whatsapp.js          Node + Baileys. Receives files, sends replies.
              |                  Does no pricing. Deliberately.
              v
        quote_cli.py             JSON bridge, one object per call
              |
    +---------+---------+
    |         |         |
core/       core/     core/      One pricing engine used by the bot, the CLI,
analyzer   pricing   messages    and any future interface. Change config.yaml
    |         |         |        and everything updates at once.
    +---------+---------+
              |
          core/db.py             SQLite. One file. Survives power cuts.
              |
           shop.py               Terminal dashboard for shop operations
```

The bot does no pricing itself. If the bot maintained its own price list, there would eventually be two price lists that disagree. One engine, one config file, zero drift.

---

## Features

### Printing and Quoting
- **Per-page colour detection.** Renders each page at 50 DPI and classifies it as mono or colour. A 60-page report with 3 colour pages is priced as 57 mono plus 3 colour. Cheaper for the student, more profitable than charging everything as colour.
- **Monotonic pricing.** The price per page never increases as the page count goes up. A safeguard prevents tier boundaries from charging 49 pages more than 50 pages.
- **Duplex as a percentage discount.** Double-sided printing is 10% off single-sided, not a flat per-sheet rate. This guarantees the customer always saves and the margin always improves, at every volume.
- **Class bundles.** One course rep, one order, 40 copies, one payment. Commission tracked internally and never shown to students.
- **Binding, lamination, and delivery zones.** All configurable from `config.yaml`.

### Cyber Cafe Services
- KRA PIN registration and retrieval
- KRA nil returns filing
- eCitizen passport application
- Certificate of good conduct
- NTSA driving license renewal
- HELB loan application
- KUCCPS course revision
- Document typing, scanning, formatting, and proofreading

### AI Pipelines (Local, GPU-accelerated)
- **CV and cover letter generation.** Uses Ollama with a quantised 7B model running locally. No API key, no per-token cost, no internet dependency. Generates a tailored CV in 10 to 20 seconds and exports to `.docx`.
- **Passport photo processing.** Detects the face, removes the background, crops to Kenyan passport standards (35mm x 45mm), and tiles onto an A4 print-ready sheet.

### M-Pesa Integration
- Flask-based callback server for Safaricom Daraja C2B.
- Automatically marks orders as paid when M-Pesa confirmation is received.

### Shop Operations Dashboard
- `python3 shop.py today` displays daily revenue, costs, net margin, and queue size.
- `python3 shop.py queue` shows all pending jobs, colour-coded by wait time.
- `python3 shop.py ready <id>` and `python3 shop.py paid <id>` update order status.
- `python3 shop.py print <id>` sends a job directly to the CUPS printer.
- `python3 shop.py reps` shows which course reps are generating business.
- `python3 shop.py dormant` lists customers who have gone quiet.
- `python3 shop.py surge on` stretches turnaround promises during exam weeks.

---

## Setup

### 1. Python Core

```bash
cd jkuat-print
source ~/master_env_setup/master_env/bin/activate
pip install -r requirements.txt
python3 -m pytest tests/ -q          # expect 49 passed
```

For Word and PowerPoint files:
```bash
sudo apt install libreoffice-writer
```

### 2. Verify Before Connecting Anything

```bash
python3 shop.py quote yourfile.pdf --copies 1 --binding spiral --zone hostels
```

This shows the exact message a customer would receive, plus cost and margin underneath. Test this against real documents before going live.

### 3. WhatsApp Bot

```bash
cd bot
npm install
node whatsapp.js          # scan the QR with your business phone, once
```

The session saves to `bot/auth/` and survives restarts.

### 4. Local AI (CV Pipeline)

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen2.5:7b-instruct-q4_K_M
```

Fits comfortably in 8GB VRAM. Generates a full CV in 10 to 20 seconds.

### 5. M-Pesa Callback Server

```bash
pip install Flask
python3 core/mpesa_server.py
```

In a separate terminal, expose the server to Safaricom:
```bash
ngrok http 5000
```

Register the ngrok URL as your C2B Validation and Confirmation URL in the Safaricom Daraja portal.

### 6. CUPS Printing (Optional)

```bash
sudo apt install libcups2-dev
pip install pycups
python3 shop.py print <order_id>
```

---

## Daily Operations

```bash
python3 shop.py today       # the five numbers that matter
python3 shop.py queue       # what needs printing, colour-coded by wait time
python3 shop.py ready 14    # mark order 14 ready
python3 shop.py paid 14
python3 shop.py print 14    # send to CUPS printer
python3 shop.py week        # weekly review with repeat rate
python3 shop.py reps        # which course reps actually send business
python3 shop.py dormant     # customers gone quiet, worth one message
python3 shop.py surge on    # exam week, stretch turnaround promises
```

---

## Configuration

All business configuration lives in `config.yaml`. Prices, costs, tiers, delivery zones, services, and capacity settings can be changed without modifying code. The pricing engine reloads the file automatically.

---

## Design Decisions

**SQLite, not Postgres.** One file, no server, survives a power cut, copies to a flash drive as a backup. At under 500 orders a day it will never be the bottleneck.

**config.yaml, not constants in code.** Prices can be changed at 11pm over SSH without touching Python.

**Cost tracked on every order, never shown to students.** Margin per order is calculated and stored for every job, ensuring the business always knows its true profitability.

**Turnaround from measured capacity, with a floor.** The system never promises faster than `min_promise_minutes`, even when the maths says it could.

**A guard rail that fires if a quote falls below cost.** If `config.yaml` is edited badly, the automated tests catch it before any customer sees an unprofitable price.

**Commission never leaks into the customer message.** Rep commissions are tracked internally and excluded from all student-facing output.

**The bot never shows a traceback.** `quote_cli.py` catches all exceptions and returns plain-language error messages.

---

## Build Order

| Week | Build | Purpose |
|------|-------|---------|
| 1 | `shop.py quote` by hand, log every order | Validate pricing against real documents |
| 2 | PDF analyser wired in, manual sending | Verify colour detection on real student files |
| 3 | WhatsApp bot live | Volume justifies automation |
| 4 | Ollama CV pipeline | CV demand peaks at attachment season |
| Month 2 | Passport photos | Build before ID and HELB season |
| Month 3 | M-Pesa integration and CUPS print server | Full payment and printing automation |

---

## Testing

Run the full test suite:
```bash
source ~/master_env_setup/master_env/bin/activate
python3 -m pytest tests/ -v
```

The test suite covers:
- Colour detection accuracy against a known fixture
- Monotonic pricing across 259 page counts
- Duplex savings and margin invariants at six volumes each
- Binding tier matching and thickness limits
- Delivery zone pricing and free delivery thresholds
- Class bundle discounts and commission isolation
- Margin protection at nine page counts
- Turnaround calculation and minimum promise enforcement
- Message formatting and cost leakage prevention
- Error handling for missing and unsupported files

---

## Project Structure

```
jkuat-print/
  ai/
    cv_pipeline.py       CV and cover letter generation via Ollama
    passport.py          Passport photo processing pipeline
  bot/
    whatsapp.js          WhatsApp bot (Node.js + Baileys)
    package.json
  core/
    analyzer.py          PDF colour detection engine
    db.py                SQLite database and analytics
    messages.py          Customer-facing message formatting
    models.py            Data models (PageInfo, DocInfo, Quote, Order)
    mpesa_server.py      M-Pesa Daraja C2B callback server
    pricing.py           Pricing engine with tier matching
  tests/
    test_core.py         49 automated tests
    fixtures/            Test PDF documents
  config.yaml            All business configuration
  quote_cli.py           JSON bridge between bot and Python core
  shop.py                Terminal dashboard for shop operations
  backup.py              Database backup utility
  requirements.txt       Python dependencies
```
