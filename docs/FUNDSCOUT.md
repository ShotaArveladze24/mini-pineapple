# 💰 Funding Scout ("Caccia ai fondi")

Calls for funding that **UN agencies can apply to**: grants, funds, challenges and prize programmes from any type of
funder (foundations, governments, development banks, the EU, multilateral funds, companies, philanthropies). The
search is made by an AI agent with web search, another Claude session, which saves its result as a JSON file; the
file is then uploaded into the app. In the hub: 📚 Knowledge → 💰 Funding Scout.

**☰** (top left) opens the menu: 📋 Calls, 📈 Trends, ⭐ Favourites, 📥 Import, ⚙️ Settings.

## How a search goes

1. **📥 Import → 📋 Copy the request** (the Calls one). It carries the Admin's criteria (below) and no date, so it can
   be **scheduled** in Claude and reused; copy it again after changing the criteria.
2. Paste it into a Claude session with **web search on**. It saves `funding-scout-YYYY-MM-DD.json`.
   If you keep the files in GitHub, any folder will do; the app only needs the file.
3. **📥 Import → 📄 Choose the .json files**, one or several at once (or paste the text) → **Import**.

The app checks each call again: calls past their deadline, outside the budget or about an excluded subject are left
out (the import line says how many and why). The same call in several files is kept once (same application page,
else same funder and title); a later file updates it, and a new deadline or amount is marked "updated" with the old
date. The Admin can undo an import: the calls that came only with that file go.

**📋 Calls** lists them, earliest deadline first: title, funder and its type, **where it is based** (city, country),
amount in USD (and as written on the page), **deadline** (red within 14 days), UN eligibility (eligible / likely /
to check), topics, and the buttons **Apply ↗** (the page where to apply) and **Info ↗**. Search by word, filter by
topic, open calls only, sort by deadline, amount or newest; ✕ Hide puts a call aside.

## 📈 Trends

Topics where funding is moving, and opportunities in them, for **BDT**, ITU's Telecommunication Development Bureau
(ITU-D), not the whole of ITU. A second request, **📥 Import → Trends → 📋 Copy the request**, also made to be scheduled
(every month, for example), asks Claude to:

1. read what BDT works on, starting from <https://www.itu.int/en/ITU-D/Pages/default.aspx>, its priorities,
   regional initiatives 2026-2029, BDT Highlights, news, projects and partnerships;
2. compare donors' calls, strategies and pledges of the last 6 months with the months before;
3. find at least 5 **new topics** beyond BDT's own where donors are putting money and BDT could contribute;
4. list opportunities for each: open and upcoming calls, standing funds, partnerships, and signals (money announced,
   no call yet).

It saves `funding-trends-YYYY-MM-DD.json`, uploaded in the same place as the calls (the app tells them apart). The page
shows each topic with its momentum (🌱 emerging, ▲ rising, ● steady, ▼ falling), how promising it is (1 to 5 stars,
with the scores of earlier reports), why, who funds it, opportunities and sources; "no source" marks a topic without
any. Momentum and stars are the AI's judgement: check the sources.

- **＋ Search calls on this topic** (Admin): adds it to the topics of the Calls request.
- **Not interested** (Admin): hides it, and the next copied Trends request leaves it out.
- **➕ Add to the calls**: copies an opportunity into 📋 Calls, where it can be a favourite and be sent by e-mail.
- The **areas to watch** are in ⚙️ Settings (emptied, they go back to BDT's own).

## Favourites and e-mail

☆ on a call adds it to **⭐ Favourites**; each person has their own list, with a personal note per call.
From there:

- **✉️ Send by e-mail**: the Pi sends the list (a table, with the notes) to up to 5 addresses, with a CSV file
  attached. Needs the mail settings below. The last addresses used are remembered.
- **✉️ Write with my mail app**: opens your own mail app with the list as text (long lists are cut: attach the CSV).
- **⬇️ CSV** (opens in Excel) and **⬇️ JSON** (the same funding-scout/1 format: it can be imported again).

## Settings (⚙️, Admin only)

- **Topics** (one per line), at first: Digital inclusion, Digital Gender Divide, ICT Accessibility, Youth in Technology.
- **Extra keywords** to search for, and subjects to **leave out**.
- **Minimum and maximum amount** in USD, at first **200,000 and 5,000,000**. A call fits when the amount one applicant
  can receive overlaps the range; a call that states no amount is kept and shown as "amount not stated".
- Language of the agent's summary.
- **Mail (SMTP)** for sending from the Pi: server, port, STARTTLS or SSL, user, password, sender address; "Test" sends
  a test e-mail. Outlook.com: `smtp-mail.outlook.com`, 587, STARTTLS. Gmail: `smtp.gmail.com`, 587, with an app
  password (Google account → Security → App passwords). The password is kept in `~/Webapp_PNC/funding-scout/.env`
  (private file) and never shown again.

## The JSON file (format `funding-scout/1`)

Published in this repository, so the other session can fetch them:

- Template: https://raw.githubusercontent.com/ShotaArveladze24/mini-pineapple/main/fundscout/import/template.json
- JSON Schema: https://raw.githubusercontent.com/ShotaArveladze24/mini-pineapple/main/fundscout/import/funding-scout.schema.json
- The request with the default criteria: [fundscout/import/PROMPT.md](../fundscout/import/PROMPT.md)
  (rebuilt with `python3 fundscout/import/make_prompt.py`; a test checks it is up to date)

```
{ "format": "funding-scout/1", "searched_at": "…", "generated_by": "…",
  "criteria": { "topics": […], "keywords": […], "min_usd": 200000, "max_usd": 5000000 },
  "summary": "…",
  "opportunities": [ { one entry per call } ] }
```

| Field | |
|---|---|
| `title`, `funder` | the call, and who gives the money |
| `funder_type` | foundation, government, multilateral, development_bank, eu, private_company, philanthropy, ngo, other |
| `funder_city`, `funder_country` | where the funder is based |
| `apply_url`, `info_url` | the page where to apply; the call's main page if different |
| `deadline`, `deadline_text` | next deadline as YYYY-MM-DD (null if rolling), and as the page states it |
| `amount_min_usd`, `amount_max_usd`, `amount_text` | per grant in USD (null if not stated), and as written with its currency |
| `topics` | the search topics it matches |
| `un_eligibility` | eligible, likely or unclear |
| `eligibility`, `regions`, `description`, `notes` | who can apply, where, what, anything to watch out for |

Every day at 07:45 the [File Watcher](FILEWATCHER.md) imports the files of Claude's scheduled tasks by itself.

## The trends file (format `funding-trends/1`)

[Request](../fundscout/import/PROMPT-TRENDS.md) · [template](../fundscout/import/trends-template.json) ·
[JSON Schema](../fundscout/import/funding-trends.schema.json). `trends` holds one entry per topic: `name`, `origin`
(bdt or new), `areas`, `momentum`, `score`, `why`, `evidence` (title, publisher, url, date), `keywords`, `funders` and
`opportunities`, which have the fields above without `topics`, plus `kind` (open_call, upcoming_call, fund,
partnership, signal) and `fit`. Opportunities past their deadline or about an excluded subject are left out; the
budget is not applied to them.

## Install, update

Auto-update installs it once (task `deploy/autoupdate/tasks/2026-12-25-install-fundscout.sh`) and restarts it when
`fundscout/` changes. By hand, on the Pi: `bash ~/Webapp_PNC/mini-pineapple/deploy/fundscout/install.sh`

| What | Where |
|---|---|
| Code | `fundscout/` in this repo: `app.py` (web, storage, e-mail), `funding.py` and `trends.py` (requests, formats, checks), Python standard library only |
| Data | `~/Webapp_PNC/funding-scout/`: `fundscout.db` (SQLite), `.env` (hub secret, mail password) |
| Service | user unit `funding-scout` → `127.0.0.1:8021`, only through the hub |
| Hub | 📚 Knowledge → 💰 Funding Scout; others than the Admin need it ticked in Admin → Access |

Logs: `journalctl --user -u funding-scout -n 50`. Tests: `python3 fundscout/tests/test_fundscout.py`.
