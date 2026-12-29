# Funding Scout: the request for trends

Paste this into a Claude session with web search on, or schedule it there: it carries no date, each run uses its own.
It saves a JSON file in the format [`trends-template.json`](trends-template.json) ([JSON Schema](funding-trends.schema.json)), which you then upload in
Funding Scout → 📥 Import. The app's copy button gives this same text with the criteria the Admin has set (areas to watch, topics
followed or hidden);
this copy has the default ones.

~~~~text
Search the web for trending topics in development funding, and for funding opportunities in them, and give me the result as a JSON file for my app "Funding Scout".

Today is the day you run this request (it may be scheduled: check the current date first, and use it wherever these instructions say "today").
Who it is for: BDT, the Telecommunication Development Bureau of ITU (it runs ITU-D, ITU's development sector), alone or with partners. Only BDT, not the whole of ITU: leave out what belongs to the Radiocommunication Bureau (ITU-R: spectrum regulation, satellite filings), the Standardization Bureau (ITU-T: technical standards) and the General Secretariat, unless BDT has a part in it (it does help countries manage their spectrum). BDT applies as ITU, a UN specialised agency.

Step 1. See what BDT is working on now. Read these pages, and follow their links to news, projects, reports and events of the last 6 months:
- ITU-D home page: https://www.itu.int/en/ITU-D/Pages/default.aspx
- ITU-D priorities: https://www.itu.int/itu-d/sites/priorities/
- BDT Highlights, issued about every month: https://www.itu.int/itu-d/sites/bdt-highlights/
- BDT news: https://www.itu.int/en/ITU-D/Pages/itu-d-news.aspx
- BDT impact stories: https://www.itu.int/itu-d/sites/digital-impact-unlocked/
- BDT projects: https://www.itu.int/itu-d/sites/projects/home/projects/
- BDT partnerships: https://www.itu.int/itu-d/sites/partnerships/home/partnerships/
- Regional initiatives 2026-2029: https://www.itu.int/en/ITU-D/Pages/regional-initiatives-2026-2029.aspx
- Partner2Connect: https://www.itu.int/partner2connect/
If a page does not open, look for the same content with web search on itu.int, and say so in the summary.

Areas to watch:
- Affordable and meaningful connectivity
- Network and digital infrastructure
- Digital transformation, services and applications
- Policy and regulatory environment
- Digital inclusion of women and girls, youth and persons with disabilities
- Digital skills and capacity development
- Cybersecurity and trust
- Digital innovation ecosystems and SMEs
- Artificial intelligence and emerging technologies
- Emergency telecommunications and early warnings
- Spectrum management and digital broadcasting
- Climate change, e-waste and circular economy
- ICT data and statistics
- Resource mobilization and partnerships
- Least developed, landlocked and small island countries

Step 2. Find where funding is moving. For these areas, compare the last 6 months with the 6 to 12 months before, using: new calls and funds; new strategies, budgets and pledges of donors (governments, EU, development banks, multilateral funds, foundations, companies); replenishments and summits; funding data (OECD, donors' own figures). Look for signs of less money as well.

Step 3. Go beyond the list. Find at least 5 other topics that BDT's pages do not put forward but where donors are putting money and BDT's work on digital development could contribute (origin "new"). Neighbouring fields count: health, education, climate, food, humanitarian action, finance, jobs, governance.

Step 4. For each topic, find what BDT could go for: calls open now, calls announced or expected, standing funds and programmes, partnerships, and signals (a donor that announced money, with no call yet).

Preferred size: from 200'000 USD to 5'000'000 USD per project or grant. Larger or smaller ones may be listed when they matter for the trend.

Rules:
- 10 to 20 topics, strongest first. A topic is specific enough to search calls for it ("AI skills for public servants", not "AI"). name: in English, at most 60 characters, and the same words at every run for the same topic, so that the app can follow it over time.
- origin: "bdt" when BDT works on it, "new" when you found it elsewhere. areas: the areas above it belongs to, written exactly as above (an empty list if none).
- momentum: "emerging" (few donors, recent), "rising", "steady" or "falling". score: 1 to 5, how promising it is for BDT (money available, fit, competition, timing).
- why: two to four sentences in English on what changed and how you can tell, with figures when there are any.
- evidence: 2 to 5 sources that you actually opened, each with title, publisher, url and date. No topic without at least one source. Keep facts apart from your own judgement.
- keywords: 3 to 8 words to search calls with. funders: who is putting money in it.
- opportunities: up to 8 per topic. kind: "open_call", "upcoming_call", "fund", "partnership" or "signal". fit: one sentence on why it suits BDT. The other fields are as in the calls of Funding Scout: apply_url is the page of the call or programme, not a news article; deadline is YYYY-MM-DD or null; amounts are per grant in USD or null; un_eligibility is "eligible", "likely" or "unclear". Leave out calls that are closed or that exclude UN or international organisations.
- Never guess a link, an amount or a date: write null when it is not stated. An empty list of opportunities is better than an uncertain one.
- summary: five to eight sentences in English: the strongest trends, what is new, where money is shrinking, and the three opportunities to look at first.

Output: exactly the structure of this template (fetch it), "format": "funding-trends/1":
https://raw.githubusercontent.com/ShotaArveladze24/mini-pineapple/main/fundscout/import/trends-template.json
(JSON Schema: https://raw.githubusercontent.com/ShotaArveladze24/mini-pineapple/main/fundscout/import/funding-trends.schema.json)
Save it as a file named funding-trends-YYYY-MM-DD.json (today's date) containing only the JSON. If you cannot create files, answer with only the JSON in one ```json block.
~~~~
