# SmartBasket AI

SmartBasket AI is a LangGraph-powered grocery planning and vendor marketplace demo for Sri Lanka. It combines a genuinely conversational chatbot, Gemini-generated meal planning, deterministic basket optimization, location-aware travel cost, vendor price publishing, and CSV catalog ingestion in one FastAPI application.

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

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --reload
```

Open `http://127.0.0.1:8000`.

## Persistence

SQLite stores vendors, products, recipes, current prices, price history, chat sessions, chat messages, agent execution traces, and scraper import runs in `grocery.db`.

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
