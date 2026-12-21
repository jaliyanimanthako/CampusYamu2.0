# CampusYamu — common tasks.  `make help` lists them.
# Targets marked (paid) call the language model (llm.provider in config/settings.yaml: OpenAI, Gemini, OpenRouter or Groq)
# or web-search APIs, with the keys in .env.

UV ?= uv
RUN = $(UV) run
KG = campusyamu.knowledge_graph
PORT ?= 8770
API_PORT ?= 8780
COMPOSE ?= docker compose

.DEFAULT_GOAL := help
.PHONY: chat-eval memory-eval langfuse-secrets langfuse-up langfuse-down llm-check handbook-update handbook-status handbook-convert handbook-test handbook-verify handbook-calibrate handbook-publish handbook-review handbook-rollback admin-api docker-admin help install install-rerank frontend-install frontend-build test web web-react api student kg kg-refresh kg-viewer kg-chat neo4j-push \
        search-chunk search-embed search-load travel-db career research clean docker-build docker-up docker-down docker-logs \
        neo4j-seed docker-demo docker-seed docker-backend

help:
	@echo "Setup"
	@echo "  make install          install the package and dependencies (uv sync)"
	@echo "  make install-rerank   also install the local cross-encoder reranker (large)"
	@echo "Run"
	@echo "  make api              the API on http://127.0.0.1:$(API_PORT)/docs (used by the web page and the mobile app)"
	@echo "  make admin-api        the admin API on http://127.0.0.1:8790/docs (handbook update, review, editions, usage)"
	@echo "  make docker-admin     the same admin API in Docker (shares data/ with the student API container)"
	@echo "  make web              built-in web page on http://127.0.0.1:$(PORT) (API: make api or make docker-backend)"
	@echo "  make web-react        build the React frontend, then serve it on http://127.0.0.1:$(PORT)"
	@echo "  make student          student pipeline in the terminal (asks the questions)"
	@echo "  make test             run the test suite"
	@echo "  make llm-check        three tiny calls to the llm.provider model: JSON, tool call, embedding (paid, ~free)"
	@echo "Knowledge graph (handbook -> rules -> graph)"
	@echo "  make kg               validate sources and rebuild the graph (no API calls)"
	@echo "  make kg-refresh       re-check owner interpretations against the rules (no API calls)"
	@echo "  make kg-viewer        rebuild the HTML graph viewer"
	@echo "  make kg-chat          graph chatbot server (paid per question)"
	@echo "  make neo4j-push       load the graph + travel data into Neo4j (needs NEO4J_* in .env)"
	@echo "  make neo4j-seed       fill Neo4j from data/: graph, travel times, handbook search (no API calls)"
	@echo "Handbook search (Neo4j vector + BM25)"
	@echo "  make search-chunk     parent/child chunks from the handbook"
	@echo "  make search-embed     embed the chunks for llm.provider (paid, cents; cached; PROVIDER=all for every key set)"
	@echo "  make search-load      load chunks + embeddings into Neo4j"
	@echo "Admin: yearly handbook update (docs/ARCHITECTURE.md)"
	@echo "  make handbook-update BOOK=new_book.pdf   the whole update, PDF to live; stops for your review and go-live"
	@echo "  make handbook-update YEAR=2026_2027      continue (YES=1 approve a paid step over the limit, GO_LIVE=1)"
	@echo "  make handbook-status YEAR=2026_2027      where it is and what it waits for"
	@echo "  make handbook-review YEAR=2026_2027      your review: AI-reader findings, AI rules, new courses' categories"
	@echo "  The single steps (used by handbook-update):"
	@echo "  make handbook-convert BOOK=~/Downloads/student_handbook_english.pdf   convert a new book + report"
	@echo "  make handbook-test    convert the live 2024/25 book and check it against the hand-made files"
	@echo "  make handbook-verify YEAR=2025_2026   AI second reader: PDF page images vs the staged data (paid;"
	@echo "                       SCOPE=all every section + cut-off row, PROVIDER=gemini, LIMIT=5 trial, DRY=1 estimate,"
	@echo "                       RESCORE=1 re-apply the checks to the saved answers, free)"
	@echo "  make handbook-calibrate   plant errors in the live year and measure what the AI catches (paid; DRY=1)"
	@echo "  make handbook-publish YEAR=2025_2026   put a checked year live: backup, install, free rules (DRY=1 rehearse)"
	@echo "  make handbook-publish YEAR=2025_2026 FINISH=1   after the paid rule extraction: graph, travel, search"
	@echo "  make handbook-review YEAR=2025_2026   approve or reject each A/L rule written by the AI (before FINISH)"
	@echo "  make handbook-rollback   switch to a saved edition (latest, or BACKUP=data/archive/<folder>; RELOAD=1 for Neo4j); saves the live one first"
	@echo "Data"
	@echo "  make travel-db        rebuild data/processed/travel/travel_times.db from the CSVs"
	@echo "  make career COURSE=\"Quantity Surveying\"   web career research for one course (paid)"
	@echo "  make research COURSE=Engineering UNI=Moratuwa   career + university website + specialisations, in parallel (paid)"
	@echo "Docker"
	@echo "  make docker-backend   start Neo4j (Docker), load it from data/, start the API, wait until healthy"
	@echo "  make docker-demo      docker-backend plus the built-in web page"
	@echo "  make docker-up        build and start API + web page (no Neo4j loading)"
	@echo "  make docker-seed      fill the Docker Neo4j from data/: graph, travel times, handbook search (no API calls)"
	@echo "  make docker-down / docker-logs"
	@echo "  make langfuse-secrets  once: Langfuse's secrets (.env.langfuse) + its API keys in .env (EMAIL=you@x.lk)"
	@echo "  make langfuse-up / langfuse-down   Langfuse alone (http://localhost:3000); or make docker-up LANGFUSE=1"
	@echo "  make clean            remove caches and build files"

install:
	$(UV) sync

install-rerank:
	$(UV) sync --extra rerank

frontend-install:
	cd frontend && npm ci

frontend-build:
	cd frontend && (test -x node_modules/.bin/tsc || npm ci) && npm run build

test:                                 # tracing off: test calls never reach Langfuse
	LANGFUSE_PUBLIC_KEY= LANGFUSE_SECRET_KEY= $(RUN) python -m unittest discover -s tests

chat-eval:                            # answer-quality test set for the course chat (paid: a few cents); see config/chat_eval.yaml
	$(RUN) python -m campusyamu.chat_eval $(ARGS)

memory-eval:                          # test set for the chat memory: rewrite, summary, facts (paid: under a cent)
	$(RUN) python -m campusyamu.chat_eval.memory $(ARGS)

handbook-convert:
	@test -n "$(BOOK)" || (echo 'usage: make handbook-convert BOOK=path/to/handbook.pdf' && exit 2)
	$(RUN) python -m campusyamu.admin_panel convert --book "$(BOOK)"

handbook-test:
	HANDBOOK_TESTS=1 $(RUN) python -m unittest tests.test_admin_handbook tests.test_admin_publish -v

VERIFY_FLAGS = $(if $(PROVIDER),--provider $(PROVIDER)) $(if $(DRY),--dry-run)

handbook-verify:
	@test -n "$(YEAR)" || (echo 'usage: make handbook-verify YEAR=2025_2026 [SCOPE=all] [PROVIDER=gemini] [LIMIT=5] [DRY=1]' && exit 2)
	$(RUN) python -m campusyamu.admin_panel verify --year $(YEAR) $(if $(SCOPE),--scope $(SCOPE)) $(if $(LIMIT),--limit $(LIMIT)) $(if $(RESCORE),--rescore) $(VERIFY_FLAGS)

handbook-calibrate:
	$(RUN) python -m campusyamu.admin_panel calibrate $(VERIFY_FLAGS)

handbook-publish:
	@test -n "$(YEAR)" || (echo 'usage: make handbook-publish YEAR=2025_2026 [DRY=1] [FINISH=1] [FORCE=1]' && exit 2)
	$(RUN) python -m campusyamu.admin_panel publish --year $(YEAR) $(if $(DRY),--dry-run) $(if $(FINISH),--finish) $(if $(FORCE),--force)

handbook-review:
	@test -n "$(YEAR)" || (echo 'usage: make handbook-review YEAR=2025_2026' && exit 2)
	$(RUN) python -m campusyamu.admin_panel review --year $(YEAR)

handbook-rollback:
	$(RUN) python -m campusyamu.admin_panel rollback $(if $(BACKUP),--backup $(BACKUP)) $(if $(RELOAD),--reload)

handbook-update:
	@test -n "$(BOOK)$(YEAR)" || (echo 'usage: make handbook-update BOOK=new_book.pdf   (or YEAR=2026_2027 to continue) [YES=1] [GO_LIVE=1] [NO_NEO4J=1]' && exit 2)
	$(RUN) python -m campusyamu.admin_panel update $(if $(BOOK),--book "$(BOOK)") $(if $(YEAR),--year $(YEAR)) $(if $(YES),--yes) $(if $(GO_LIVE),--go-live) $(if $(FORCE),--force) $(if $(REVERIFY),--reverify) $(if $(NO_NEO4J),--no-neo4j)

handbook-status:
	@test -n "$(YEAR)" || (echo 'usage: make handbook-status YEAR=2026_2027' && exit 2)
	$(RUN) python -m campusyamu.admin_panel status --year $(YEAR)

llm-check:
	$(RUN) python -m campusyamu.core.llm --check

web:
	$(RUN) python -m campusyamu.web --port $(PORT) --page builtin

web-react: frontend-build
	$(RUN) python -m campusyamu.web --port $(PORT)

api:
	$(RUN) python -m campusyamu.api --port $(API_PORT)

admin-api:                            # the admin API (http://127.0.0.1:8790/docs), this machine only
	$(RUN) python -m campusyamu.admin_api

student:
	$(RUN) python -m campusyamu.pipeline

kg:
	$(RUN) python -m $(KG).source_registry
	$(RUN) python -m $(KG).build_graph

kg-refresh:
	$(RUN) python -m $(KG).handbook_prose --refresh-deterministic
	$(RUN) python -m $(KG).build_graph

kg-viewer:
	$(RUN) python -m $(KG).graph_viewer

kg-chat:
	$(RUN) python -m $(KG).chat_server

neo4j-seed:
	$(RUN) python -m campusyamu.neo4j_seed

neo4j-push:
	$(RUN) python -m $(KG).neo4j_export --push
	$(RUN) python -m campusyamu.agents.travel_time.neo4j_load

search-chunk:
	$(RUN) python -m campusyamu.handbook_search chunk

search-embed:
	$(RUN) python -m campusyamu.handbook_search embed $(if $(PROVIDER),--provider $(PROVIDER))

search-load:
	$(RUN) python -m campusyamu.handbook_search load

travel-db:
	$(RUN) python -m campusyamu.agents.travel_time.build_db

career:
	@test -n "$(COURSE)" || (echo 'usage: make career COURSE="Quantity Surveying"' && exit 1)
	$(RUN) python -m campusyamu.web.career_outlook --course "$(COURSE)"

research:
	$(RUN) python -m campusyamu.web.course_research --course "$(COURSE)" --university "$(UNI)"

clean:
	find . -name __pycache__ -type d -prune -not -path "./.venv/*" -exec rm -rf {} +
	rm -rf .pytest_cache build dist src/*.egg-info

docker-build:
	$(COMPOSE) build api

# Neo4j: your own instance (NEO4J_URI_DOCKER in .env, default Neo4j Desktop on this machine).
docker-backend:
	$(COMPOSE) build api
	$(COMPOSE) run --rm seed
	$(COMPOSE) up -d --wait api
	@echo "backend ready: http://127.0.0.1:8780   docs: http://127.0.0.1:8780/docs   OpenAPI: /openapi.json"

docker-admin:                         # the admin API in Docker (needs ADMIN_TOKEN or SUPABASE_URL in .env)
	$(COMPOSE) build admin-api
	$(COMPOSE) up -d --wait admin-api
	@echo "admin API ready: http://127.0.0.1:8790/docs   (this machine only; docs/ADMIN_API.md)"

docker-demo: docker-backend
	$(COMPOSE) up -d --wait web
	@echo "frontend: http://127.0.0.1:8770"

# Langfuse only when asked (it needs ~1.5-2 GB): make docker-up LANGFUSE=1, or make langfuse-up later.
# Without it the app runs as usual and tracing is simply off.
WITH_LANGFUSE := $(if $(LANGFUSE),$(if $(wildcard .env.langfuse),yes,),)
LANGFUSE_SERVICES := langfuse-web langfuse-worker

docker-up:
	$(COMPOSE) $(if $(WITH_LANGFUSE),--profile langfuse) up --build -d --wait api web admin-api $(if $(WITH_LANGFUSE),$(LANGFUSE_SERVICES))
	@echo "API: http://127.0.0.1:8780/docs   frontend: http://127.0.0.1:8770   admin: http://127.0.0.1:8770/ctrl"
	@echo "Neo4j Browser: http://localhost:7475   (empty the first time: make docker-seed)"
	@$(if $(WITH_LANGFUSE),echo "Langfuse: http://localhost:3000  (login: LANGFUSE_INIT_USER_EMAIL / _PASSWORD in .env.langfuse)",echo "Langfuse: not started (make langfuse-up, or make docker-up LANGFUSE=1; make langfuse-secrets once first)")

langfuse-secrets:                     # once: .env.langfuse (Langfuse's secrets + first login) and the API keys in .env
	$(RUN) python -m campusyamu.core.langfuse_setup $(if $(EMAIL),--email "$(EMAIL)") $(if $(FORCE),--force)

langfuse-up:                          # Langfuse alone (http://localhost:3000)
	$(COMPOSE) --profile langfuse up -d --wait $(LANGFUSE_SERVICES)

langfuse-down:                        # stop Langfuse; its data stays in the Docker volumes
	$(COMPOSE) --profile langfuse stop $(LANGFUSE_SERVICES) langfuse-postgres langfuse-clickhouse langfuse-redis langfuse-minio

docker-seed:                          # fill the Docker Neo4j from data/ (starts it if needed; safe to re-run)
	$(COMPOSE) run --rm seed

docker-down:                          # everything, Langfuse too; data stays in the Docker volumes
	$(COMPOSE) --profile langfuse down

docker-logs:
	$(COMPOSE) logs -f api
