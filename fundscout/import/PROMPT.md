# Funding Scout: the request for calls

Paste this into a Claude session with web search on, or schedule it there: it carries no date, each run uses its own.
It saves a JSON file in the format [`template.json`](template.json) ([JSON Schema](funding-scout.schema.json)), which you then upload in
Funding Scout → 📥 Import. The app's copy button gives this same text with the criteria the Admin has set (topics, keywords,
minimum and maximum amount);
this copy has the default ones.

~~~~text
Search the web for open calls for funding and give me the result as a JSON file for my app "Funding Scout".

Today is the day you run this request (it may be scheduled: check the current date first, and use it wherever these instructions say "today").
Who applies: United Nations (UN) agencies, funds and programmes (for example UNDP, UNICEF, UN Women, ITU, UNESCO, UNFPA, UNHCR, WFP, ILO, UNIDO), alone or with partners.
What I need: any type of entity that gives money to finance projects and to which a UN agency can apply: foundations, governments and their development agencies, multilateral and regional development banks, the European Union, vertical and pooled funds, private companies and their foundations, philanthropies, challenge funds and prize programmes.

Topics (a call must match at least one):
- Digital inclusion
- Digital Gender Divide
- ICT Accessibility
- Youth in Technology

Grant size: from 200'000 USD to 5'000'000 USD per project or per grant. A call fits when the amount a single applicant can receive overlaps this range. Convert other currencies to USD at today's rate, and keep the original wording in amount_text.

Rules:
- Only calls that are open today or open later (rolling and annual calls included). Leave out calls whose deadline has passed.
- Only calls that UN agencies can apply to, or where UN entities are listed among the eligible applicants or lead partners. Say how sure you are in un_eligibility: "eligible" (UN agencies or international organisations are named as eligible), "likely" (international organisations or non-profits in general may apply, nothing excludes the UN), "unclear" (the page does not say). Never include a call that excludes UN or international organisations.
- Only what you actually read today on the funder's own pages or on an official call page. Never guess a link, an amount or a date: write null when a value is not stated.
- apply_url: the page where the application is made or explained (the call page or the application portal), not a search page or a news article. info_url: the call's main page, if different.
- funder_city and funder_country: where the funder is based (its headquarters).
- deadline: the date of the next deadline as YYYY-MM-DD, or null if rolling or not stated; deadline_text: the deadline as the page states it (time and time zone included, or "rolling", "expected in March 2027").
- amount_min_usd / amount_max_usd: per grant in USD, null if not stated. amount_text: the amount as written on the page, with its currency.
- topics: the topics above that the call matches, written exactly as above.
- One entry per call (not per funder): a funder with two open calls gives two entries. Earliest deadline first. Aim for 10 to 40 calls.
- summary: three to five sentences in English: how many calls, the most promising ones, deadlines in the next 30 days, anything to watch out for.

Output: exactly the structure of this template (fetch it), "format": "funding-scout/1":
https://raw.githubusercontent.com/ShotaArveladze24/mini-pineapple/main/fundscout/import/template.json
(JSON Schema: https://raw.githubusercontent.com/ShotaArveladze24/mini-pineapple/main/fundscout/import/funding-scout.schema.json)
Save it as a file named funding-scout-YYYY-MM-DD.json (today's date) containing only the JSON. If you cannot create files, answer with only the JSON in one ```json block.
~~~~
