# JKUAT Print & Digital Services — Software

Order intake, automatic quoting, and shop operations for a campus print
business in Juja. Built to run on one Ubuntu machine with a GPU.

**Status:** core is built and tested. 49 tests passing.

---

## What it does

A student sends a PDF to your WhatsApp at 1am. Within a few seconds they get
back an exact price, which specific pages are colour, how long it will take,
and how to pay. You are asleep. In the morning the job is already in your
queue with the margin calculated.

Nobody else near JKUAT does this. That is the whole point.

---

## Architecture

```
       WhatsApp (student)
              |
        bot/whatsapp.js          Node + Baileys. Receives files, sends replies.
              |                  Does NO pricing. Deliberately.
              v
        quote_cli.py             JSON bridge, one object per call
              |
    +---------+---------+
    |         |         |
core/       core/     core/      One pricing engine used by the bot, the CLI,
analyzer   pricing   messages    and anything you build later. Change
    |         |         |        config.yaml and everything updates at once.
    +---------+---------+
              |
          core/db.py             SQLite. One file. Survives power cuts.
              |
           shop.py               Your terminal dashboard
```

**Why the bot does no pricing:** if the bot had its own price list you would
eventually have two price lists that disagree. One engine, one config file,
no drift.

---

## Setup

### 1. Python core

```bash
cd jkuat-print
pip install -r requirements.txt
python3 -m pytest tests/ -q          # expect 49 passed
```

For Word and PowerPoint files students send:
```bash
sudo apt install libreoffice-writer
```

### 2. Try it before connecting anything

```bash
python3 shop.py quote yourfile.pdf --copies 1 --binding spiral --zone hostels
```

You will see the exact message a customer would get, plus your cost and margin
underneath. Run this against 20 real documents before you trust it with money.

### 3. WhatsApp bot

```bash
cd bot
npm install
node whatsapp.js          # scan the QR with your business phone, once
```

The session saves to `bot/auth/` and survives restarts.

### 4. Local AI (optional, do this in week 4)

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen2.5:7b-instruct-q4_K_M
```

Fits comfortably in 8GB VRAM. Generates a full CV in 10 to 20 seconds.

---

## Daily use

```bash
python3 shop.py today       # the five numbers that matter
python3 shop.py queue       # what needs printing, colour-coded by wait time
python3 shop.py ready 14    # mark order 14 ready
python3 shop.py paid 14
python3 shop.py week        # weekly review with repeat rate
python3 shop.py reps        # which course reps actually send business
python3 shop.py dormant     # customers gone quiet, worth one message
python3 shop.py surge on    # exam week, stretch turnaround promises
```

---

## The commercially important parts

### Per-page colour detection

A 60-page project report typically has 3 colour pages and 57 pages of black
text. Every other shop either charges colour for all 60 (student overpays,
you lose the job) or mono for all 60 (you eat the ink cost).

This charges 57 mono plus 3 colour. **Cheaper than the first, more profitable
than the second.** It only works because a machine counts, not a person.

Detection renders each page at 50 DPI and checks whether R, G and B differ by
more than 25 on enough pixels. The tolerance exists because anti-aliased black
text produces slightly off-grey pixels; without it every page reads as colour
and you overcharge everyone.

Verified exact on the test fixture: 60 pages, colour found on 5, 6 and 22.
About 1.5 seconds for a 60-page document.

### Monotonic pricing

Naive tier lookup charges 49 pages KSh 245 and 50 pages KSh 200. **The student
with less work pays more.** They notice and they screenshot it.

`_line_price()` prices at every tier the customer could reach and charges the
lowest, so the total never decreases as pages increase. `test_bulk_is_never_
more_expensive` checks this across 259 page counts on every run.

This bug was in the first version of this code. The test found it.

### Duplex as a percentage, not a flat rate

The first version charged a flat KSh 8 per sheet. At the 200+ bulk tier of
KSh 3.50/page that is **more expensive** than single-sided. The bot would have
advertised a KSh 125 "saving" that was actually a KSh 125 penalty.

Now it is 10% off the single-sided total, calibrated so it always saves the
customer money and always improves your margin (duplex halves your paper use,
which is worth KSh 0.55/page against a discount costing KSh 0.50/page).

Two parametrised tests check both invariants at six volumes each.

### Class bundle

One course rep, one folder, 40 copies, one delivery, one payment.

Real numbers from the test fixture (60-page report, 40 copies, spiral bound):

| | |
|---|---|
| Revenue | KSh 12,474 |
| Consumables | KSh 5,531 |
| Rep commission (15%) | KSh 1,871 |
| **Net to you** | **KSh 5,072** |

That is one conversation. Chasing 40 students individually for the same money
is a lost day. This is the highest-leverage product in the business and the
reason `shop.py reps` exists.

---

## Design decisions worth defending

**SQLite, not Postgres.** One file, no server, survives a power cut, copies to
a flash drive as a backup. At under 500 orders a day it will never be the
bottleneck. Postgres would be resume-driven development.

**config.yaml, not constants in code.** You change prices at 11pm on your phone
over SSH without touching Python. `pricer.reload()` picks it up with no restart.

**Cost tracked on every order, never shown.** "Busy all week, made nothing" is
the most common way a print shop dies, and it only happens to people who do not
measure margin per order. `q.total` goes to the customer, `q.cost` goes to the
database.

**Turnaround from measured capacity, with a floor.** Promising 30 minutes and
delivering in 90 loses a customer permanently. Promising 90 and delivering in
40 earns a referral. `min_promise_minutes` stops the maths from promising
something physically impossible on a small job.

**A guard rail that fires if a quote falls below cost.** If config.yaml is ever
edited badly, `test_never_quote_below_cost` catches it at nine page counts
before a customer ever sees it.

**Commission never leaks into the customer message.** `test_commission_is_
internal_only` asserts the word does not appear in rendered output.

**The bot never shows a traceback.** `quote_cli.py` catches everything and
returns a plain-language message. A student should never see a Python stack
trace.

---

## Build order

Do not build all of this before you open. Ship with a printer and a phone.

| Week | Build | Why then |
|---|---|---|
| 1 | `shop.py quote` by hand, log every order | Prove the pricing against real documents |
| 2 | PDF analyzer wired in, still send manually | Verify colour detection on real student files |
| 3 | WhatsApp bot live | Now you have enough volume for it to matter |
| 4 | Ollama CV pipeline | CV demand peaks at attachment season |
| Month 2 | Passport photos | Build before ID and HELB season |
| Month 3 | Campus print server (CUPS on JKUAT WiFi) | Also Linux server practice for AegisVeritas |

---

## What is not built yet

Written and ready to wire up, not yet tested end to end:

- `ai/cv_pipeline.py` — needs Ollama running locally to test
- `ai/passport.py` — needs `opencv-python` and `rembg` installed
- Campus print server (CUPS)
- M-Pesa payment confirmation matching (Daraja C2B callback)

The core (analyzer, pricing, messages, db) is tested and works.

---

## A note on time

Your capstone defence is 30 November to 11 December. This software is designed
so the business can run on about two hours a day once the bot is live, and so
someone else can operate the machines from the `shop.py queue` output without
knowing anything about pricing.

Build it in that order and it stays a business rather than becoming a second
capstone.
