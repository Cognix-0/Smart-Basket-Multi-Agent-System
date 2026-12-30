# SathiMalla

A family grocery planner for Sri Lanka. It grew out of SmartBasket AI, built by Team Dark Horse for the AGENTRIX '26 hackathon.

SathiMalla is a LangGraph-powered grocery planning and vendor marketplace demo for Sri Lanka. It combines a genuinely conversational chatbot, Gemini-generated meal planning, deterministic basket optimization, location-aware travel cost, vendor price publishing, and CSV catalog ingestion in one FastAPI application.

## Agent workflow

The Supervisor first classifies intent:

- Greetings and ordinary questions route to the **Conversation Agent** without creating an unwanted plan. Session facts such as the user's name are remembered in SQLite.
- Planning requests follow `Supervisor -> Gemini Meal Planner -> Ingredient Parser -> Basket Optimizer -> Critic -> Vendor Recommender -> Response Composer`, where the **Critic can send the plan back to the Meal Planner**.

- **Supervisor** uses structured Gemini extraction, with a validated offline parser for greetings, weeks, budget, family size, diet, and optimization mode.
- **Meal Planner** uses Gemini to create varied meals grounded exclusively in the SQL product catalog. The offline fallback also contains varied localized meals.
- **Ingredient Parser** scales and aggregates quantities for the household.
- **Basket Optimizer** evaluates product cost plus estimated return travel cost.
- **Critic** checks the costed basket against the budget. If it misses, it calls catalog tools to find real cheaper substitutes and sends a concrete revision instruction back to the Meal Planner.
- **Vendor Recommender** creates the ranked split-vendor route.
- **Response Composer** returns the unified chatbot answer.

## Agentic behaviour

The graph is a **cycle, not a straight pipeline**. The Critic closes a goal-seeking loop:

```
meal_planner -> ingredient_parser -> basket_optimizer -> critic
                      ^                                    |
                      +----------- revise -----------------+
                                                           |
                                            accept -> vendor_recommender
```

- **Self-revision.** An over-budget basket is replanned rather than merely reported.
  Measured: Rs. 6,466 -> Rs. 2,530 against a Rs. 4,000 budget in one revision.
- **Tool use.** The Critic calls `search_catalog`, `get_cheapest_price` and
  `find_cheaper_substitute` (`agents/tools.py`) through Gemini automatic function
  calling. Every tool reads SQL only, so the model can never invent a product or price.
- **Safety caps.** At most `MAX_ATTEMPTS = 3` planning passes, a graph
  `recursion_limit` of 40, and `best_result` so a later pass can never return a
  worse basket than an earlier one. Without AI the Critic still works, using a
  deterministic substitution critique.
- **Long-term memory.** `UserMemory` keeps facts per browser token, so a brand new
  chat still recalls a returning visitor. `GET /api/memory` shows it;
  `DELETE /api/memory` erases it.

Not yet done: LangGraph checkpointing. It requires every state value to be
msgpack-serializable, and the graph currently carries the live SQLAlchemy
`Session` in state (`Type is not msgpack serializable: Session`). Moving `db`
out of state into runtime context would unlock checkpointing, resumable runs and
human-in-the-loop interrupts.

The workflow supports Budget, Balanced, and Convenience modes, and understands requests up to four weeks. Gemini planning automatically retries on the fast model during transient model outages, then uses a varied grounded fallback if necessary. The UI reports the actual meal-plan generator rather than inferring it from other AI nodes.

## Security

Before running, copy `.env.example` to `.env` and fill it in. **`.env` is not tracked by git** - never commit it.

- `GEMINI_API_KEY` - your Gemini key.
- `ADMIN_API_KEY` - shared secret for marketplace writes. Generate with
  `python -c "import secrets; print(secrets.token_urlsafe(24))"`.
  If it is unset, vendor/price/scraper endpoints return **503** rather than being publicly writable.

Access model:

- **Marketplace writes** (`POST /api/vendors`, `POST /api/prices`, `POST /shop-owner/update-price`,
  `POST /api/scraper/run`) require the `X-Admin-Key` header. Paste the key once in the
  Vendor studio -> Admin access card; it is kept in browser storage only.
- **Chats** are scoped to an opaque per-browser `X-Owner-Token`. A visitor can only list, read,
  continue or delete their own conversations; everyone else gets `404`. Chats created before this
  scoping existed have no owner and are unreachable by design.
- **Rate limits**: 15 chats/min and 60 writes/min per caller, returning `429` with `Retry-After`.
- Messages are capped at 2000 characters. Internal exception text is never returned to clients.
- Deleting a chat now also deletes its remembered facts and agent traces.

## Run locally

You need Python 3.11+ and Node 22+.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # then add your GEMINI_API_KEY
python seed_data.py             # demo shops and prices (resets prices and recipes, keeps chats)
cd web && npm ci && npm run build && cd ..
uvicorn main:app --reload
```

Open `http://127.0.0.1:8000`. Without a Gemini key it still plans, using its own rules.

To work on the screens, keep `uvicorn` running and run `npm run dev` inside `web/` in a second terminal.

Tests: `pip install httpx`, then `python -m unittest discover -s tests`. The plan tests never call Gemini.

Evals: `python evals/run_evals.py | tee evals/last_run.txt` tests the AI itself. It scores Gemini against the backup rules on labelled messages in `evals/messages.jsonl` and on finished plans. `evals/new_messages.jsonl` is a second set, written after the first run, to check that a fix works on messages it was not built from. It uses about 50 Gemini calls, or more when plans go over budget.

Search exam: `python evals/run_search.py` compares searching by meaning with matching words, on the recipes in `data/recipes.json`.

## Deploy on Render

One Python web service runs everything.

- Build: `pip install -r requirements.txt && cd web && npm ci && npm run build`
- Start: `python seed_data.py --if-empty && uvicorn main:app --host 0.0.0.0 --port $PORT`
- Environment: everything in `.env.example`, plus `NODE_VERSION=22`

## The plan screen

The React app in `web/` uses three routes in `plans.py`:

- `POST /api/plans` makes a plan from the form, or from a typed message. If something is missing it returns `missing` instead of guessing.
- `POST /api/plans/{id}/change` changes only the dinners the family means, through the **Plan Editor** agent. The new dinner then goes through the same Ingredient Parser, Basket Optimizer and Critic.
- `GET /api/plans/{id}` reads a saved plan back.

Foods a family refuses are removed from the catalog before planning, and any AI dinner that still uses one is thrown away in code. This is not an allergy guarantee: the catalog does not know what is inside packets such as noodles.

The old interface is still at `/app`.

## Persistence

Set `DATABASE_URL` to a Postgres address (such as Neon) and everything is kept there, including recipe vectors in pgvector. Without it the app uses a local SQLite file and finds recipes by matching words. Careful: `python seed_data.py` resets whichever database `DATABASE_URL` points to.

The database stores vendors, products, recipes, current prices, price history, chat sessions, chat messages, agent execution traces, and scraper import runs.

Demo scraper feeds are in `data/demo_feeds/`. Run them from the **Scraper lab** in the UI; the importer can create missing vendors/products and update existing prices while retaining a price audit trail.

## Main API routes

- `POST /api/chat` - run the complete LangGraph workflow
- `GET /api/chats` - list saved conversations
- `POST /api/vendors` - register a marketplace vendor
- `POST /api/prices` - publish or update a vendor price
- `POST /api/scraper/run` - ingest a bundled demo CSV
- `GET /api/agent-runs` - inspect persisted node executions
- `GET /api/memory`, `DELETE /api/memory` - inspect or erase long-term memory
- `GET /api/dashboard` - marketplace summary

The original planning and AI-report routes are retained for compatibility.
