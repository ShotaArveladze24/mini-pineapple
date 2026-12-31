# 🏷️ Offer Scout ("Caccia all'offerta")

AI agents look every morning for offers on the products you set, until you switch a product off. Each product has a
**maximum price** and three agents, each a separate search with live web search:

| Agent | Looks at |
|---|---|
| 🛒 Online shops | the websites always checked (below), then other Swiss online shops (Galaxus, Digitec, Brack, Microspot, Interdiscount, MediaMarkt, Fust, Conforama, Manor…), and foreign shops only if they deliver to Switzerland |
| 📍 Geneva stores | physical shops in the canton of Geneva, with their address (never France or other cantons) |
| 🏷️ Promotions | toppreise.ch, daily deals, discounts, outlet and ex-display offers, this week's flyers |

Delivery costs, delivery dates and the nearest store are looked up for postcode **1202 Genève** (`DELIVERY_ZIP` in
`offerscout/agents.py`).

The first product is there from the start: **Lavatrice a carica dall'alto, 350–1000 CHF, no Candy**, all three
agents.

Each product has a **price range** (minimum and maximum, CHF incl. VAT) and a list of **excluded brands**. Both go
into the agents' instructions and into the request for another session, and the Pi also drops by itself any offer
outside the range or of an excluded brand (its brand field, or the brand as a word in its title). Only the Admin sets
the price range and adds products; other users can change the rest (description, brands, agents, Telegram, on/off).

**Websites always checked** (⚙️ Settings, Admin; one per line): **galaxus.ch, toppreise.ch, noeletv.ch** at first.
Every product's request for another session, and the app's own online and promotions agents, must look at each of
them every time and say in the summary what each one has.

## Import results from another AI session (the default)

Offer Scout starts with no AI of its own ("None: I import the results" in ⚙️ Settings). For each search:

1. Open the product → **📥 Importa risultati** → **📋 Copia la richiesta**. This copies a ready request with the product,
   the maximum price, the three searches above and the link to the template.
2. Paste it into another Claude session with web search. It answers with a `.json` file in the format below.
3. Back in the product: **📄 Scegli il file .json** (or paste the text, even with a ```json block around it) →
   **Importa**.

Or automatically: every day at 07:45 the [File Watcher](FILEWATCHER.md) imports the files of Claude's scheduled tasks.

Format `offer-scout/1`, public links that the other session can fetch:

- Template: https://raw.githubusercontent.com/ShotaArveladze24/mini-pineapple/main/offerscout/import/template.json
- JSON Schema: https://raw.githubusercontent.com/ShotaArveladze24/mini-pineapple/main/offerscout/import/offer-scout.schema.json

Each offer: `source` (online | stores | deals), `title`, `brand`, `model`, `price_chf`, `regular_price_chf`, `shop`,
`url`, `channel` (online | store), `store_address`, `availability`, `delivery`, `notes`. The template's two sample
offers (shop "Example…") are ignored if left in. An import goes through the same steps as a search of its own (next
section): above the maximum dropped, links opened from the Pi, new offers and price drops marked. It sends no
Telegram message; the history shows it with 📥.

Each import is compared with the prices already known for the same offer (same shop and model): the product page
shows a "Prices compared with last time" box (↘ cheaper, ↗ dearer, how many stayed the same), each offer carries a
↘ −x CHF / ↗ +x CHF mark for the change in its latest import, and the import's line in the history lists every change
("Galaxus TDLR 6230: 749 → 699 CHF"). Searches made by the app's own agents are compared the same way.

## What happens every morning

At the set time (default 07:00, Geneva time) each active product is searched once, one after the other. If the Pi
was off then, the search runs when it is back the same day. Then the app:

1. drops every offer above the maximum price and anything without a usable price;
2. opens each shop link itself (from the Pi) and checks the price is on the page: **✓ price on the page**, *price
   not confirmed* (many shops build the page with JavaScript, so this is not proof of a wrong price) or *page not
   opened*. Links to the Pi's own network are never opened;
3. compares with the earlier days: 🆕 new offers, ↘ price drops, the lowest price seen, offers no longer found;
4. sends a Telegram message to the product's owner (only when something is new or cheaper, every morning, or never:
   set per product).

The agents' summaries, every search (cost, number of web searches, errors per agent) and the offers stay in the app.
✕ hides an offer you are not interested in. "🔎 Search now" runs a search at once.

## Settings (Admin)

⚙️ Settings in the app; only the Admin sees and changes them. The keys go into `~/Webapp_PNC/offer-scout/.env`
(private file) and never reach the browser again (only their last 4 characters).

- **Gemini (Google), free tier**: needs a paid Google plan for the search part in practice (free keys were refused); a key from aistudio.google.com/apikey (the same kind DeutschPath
  uses). Model `gemini-flash-latest` with Google Search grounding; free within Google's daily limits. "Test the key"
  checks the key and that the model exists for it. If Google retires the set model, the app moves to the newest
  stable Flash model the key can use, by itself, and notes it in the search's log. Gemini is less careful with prices
  and links than Claude, which the Pi's link check helps with.
- **Claude (Anthropic), paid**, if you switch to it: an API key from the Claude Console (platform.claude.com →
  API keys). Default model
  `claude-opus-5-6` with web search and web fetch; effort *medium* (low is cheaper, high more thorough). Opus 5.6
  needs the organization's default 30-day data retention. Prices: $4 per million input tokens, $20 per million output
  tokens and $10 per 1,000 web searches; each agent uses at most 8 searches and 8 page reads. Estimate, not measured:
  roughly $0.50–1.50 for one product's morning search (three agents), so $15–45 a month per active product.
  Lower effort, fewer agents or Gemini cost less. The real cost of every search is in its history, and the
  month's total is on the product's card.
- Search time, and the language of the agents' summaries.

Without a key the morning search waits and nothing is sent anywhere; once the Admin saves a key, today's search
starts within a minute.

**Telegram** (optional): hub → Admin → Apps → Offer Scout → Telegram bot. The hub's own bot works, since everyone has
already started it. Messages go to the person who added the product (the first product goes to the first Admin who
opens the app). Settings → "Send me a test message" checks it.

## Install, update

Auto-update installs it once (task `deploy/autoupdate/tasks/2026-12-22-install-offerscout.sh`), restarts it when
`offerscout/` changes and runs the install again when `deploy/offerscout/` changes. By hand, on the Pi:

    bash ~/Webapp_PNC/mini-pineapple/deploy/offerscout/install.sh

| What | Where |
|---|---|
| Code | `offerscout/` in this repo: `app.py` (web, schedule, storage), `agents.py` (the agents and checks) |
| Data | `~/Webapp_PNC/offer-scout/`: `offerscout.db` (SQLite), `.env` (secret, keys, bot), `venv/` (`anthropic` SDK) |
| Service | user unit `offer-scout` → `127.0.0.1:8020`, only through the hub |
| Hub | 🧰 Tools → 🏷️ Offer Scout; others than the Admin need it ticked in Admin → Access |

Logs: `journalctl --user -u offer-scout -n 50`. Tests (no key, no cost: local fakes of the APIs and shops):
`~/Webapp_PNC/offer-scout/venv/bin/python offerscout/tests/test_offerscout.py`.
