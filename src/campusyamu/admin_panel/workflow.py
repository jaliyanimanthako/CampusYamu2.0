"""The yearly handbook update as one resumable workflow: PDF -> checked knowledge base and search -> live.

    make handbook-update BOOK=~/Downloads/new_book.pdf   # start
    make handbook-update YEAR=2026_2027                  # continue (after a review, a fix, a price check)
    make handbook-status YEAR=2026_2027                  # where it is and what it waits for

Stages (each run goes as far as it can and says why it stopped):

  preflight  API keys, Neo4j reachable, disk space
  convert    PDF -> data/staging/<year>/ (stops on converter problems)
  verify     AI second reader of the pages (paid; skipped when verify.json already exists)
  rules      in data/staging/<year>/build/: registry, tables, names, programmes, rules from the code
             parsers, last year's rule wherever the requirement text is unchanged (free)
  ai_rules   the AI writes the rules for sections with new wording (paid); rules failing the automatic
             checks go back to the AI (up to 3 rounds)
  review     YOU: tick each AI-reader finding, approve each AI rule, confirm the interest categories of new
             courses (make handbook-review YEAR=...)
  build      knowledge graph (must validate), viewer, travel times, search chunks, embeddings (paid, cents)
  tests      the whole test suite on the staged build, plus the reference student's results
  go_live    YOU: what changes for students; GO_LIVE=1 (or answer y) to continue
  swap       back up live (data/archive/), copy the build in, import a new cut-off year
  load       Neo4j: graph, travel times, handbook search

Nothing live changes before the swap: every step until then runs with CAMPUSYAMU_HOME set to the build
folder, a project-shaped tree whose unchanged parts (reference data, Z-scores, travel inputs, config, .env)
are links to the live ones.

Paid steps run on their own while the update's estimated total stays under handbook_update.spend_limit_usd
(settings.yaml); a step that would go over it, or whose model has no price there, asks first.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from campusyamu.core import edition, paths, settings

from . import publish

STAGES = ("preflight", "convert", "verify", "rules", "ai_rules", "review", "build", "tests", "go_live", "swap",
          "load", "done")
KG = Path("data/processed/knowledge_graph")
TRAVEL = Path("data/processed/travel")
HANDBOOK = Path("data/raw/handbook")
REFERENCE = Path("data/reference")
LINKED = (Path("data/raw/zscores"), Path("data/raw/travel"), Path("data/cache"), Path("config"))
MAX_AI_ROUNDS = 3
INSTRUCTION_TOKENS = 1_700                   # the rule-extraction instructions (estimate only)


class Stop(Exception):
    """The workflow waits (for you, for a price, for a fix): not an error. Re-run to continue."""


class Failed(RuntimeError):
    """A step failed; fix the cause and re-run."""


class GoBack(Exception):
    """Return to an earlier stage in the same run (e.g. a rule you rejected goes back to the AI)."""

    def __init__(self, stage: str, why: str) -> None:
        super().__init__(why)
        self.stage = stage


def _say(message: str) -> None:
    print(message, flush=True)


# --- state -------------------------------------------------------------------------------------------------
def stage_dir(year: str) -> Path:
    return paths.STAGING_DIR / year.replace("/", "_")


def build_root(year: str) -> Path:
    return stage_dir(year) / "build"


def load_state(year: str) -> dict[str, Any] | None:
    path = stage_dir(year) / "workflow.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def save_state(state: dict[str, Any]) -> None:
    path = stage_dir(state["year"]) / "workflow.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def _log(state: dict[str, Any], stage: str, message: str) -> None:
    state.setdefault("log", []).append({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "stage": stage, "message": message})


# --- running a step in the build folder --------------------------------------------------------------------
def run_in(root: Path, module: str, *args: str, show: bool = False, check: bool = True) -> subprocess.CompletedProcess:
    """`python -m module args` with the build folder as the project root (stdout shown live when `show`)."""

    env = {**os.environ, "CAMPUSYAMU_HOME": str(root)}
    result = subprocess.run([sys.executable, "-m", module, *args], env=env, cwd=paths.PROJECT_ROOT,
                            capture_output=not show, text=True)
    if check and result.returncode != 0:
        tail = "" if show else ((result.stdout or "") + (result.stderr or ""))[-2500:]
        raise Failed(f"{module} {' '.join(args)} failed (exit {result.returncode})\n{tail}")
    return result


def run_code(root: Path, code: str) -> str:
    env = {**os.environ, "CAMPUSYAMU_HOME": str(root)}
    result = subprocess.run([sys.executable, "-c", code], env=env, cwd=paths.PROJECT_ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        raise Failed(f"{code[:60]}… failed:\n{(result.stdout + result.stderr)[-2500:]}")
    return result.stdout


# --- money -------------------------------------------------------------------------------------------------
def price(model: str) -> tuple[float, float] | None:
    """USD per million tokens (input, output): Langfuse's price list when it runs (the same prices it uses
    for the actual costs), otherwise handbook_update.prices_usd_per_million_tokens in settings.yaml."""

    from . import usage

    found = usage.model_price(model) if usage.host() else None
    if found:
        return found
    table = settings.get("handbook_update.prices_usd_per_million_tokens") or {}
    value = table.get(model)
    if not value or len(value) != 2 or value[0] is None:
        return None
    return float(value[0]), float(value[1] or 0)


def cost(model: str, input_tokens: int, output_tokens: int) -> float | None:
    p = price(model)
    return None if p is None else (input_tokens * p[0] + output_tokens * p[1]) / 1_000_000


def spend(state: dict[str, Any], step: str, estimate: float | None, approve: Callable[[str], bool]) -> None:
    """Allow a paid step: automatically under the limit, otherwise only when `approve` says yes."""

    limit = float(settings.get("handbook_update.spend_limit_usd", 5) or 0)
    spent = float(state.get("spent_usd", 0))
    if estimate is None:
        question = (f"{step}: the cost cannot be estimated (a model has no price in settings.yaml "
                    "handbook_update.prices_usd_per_million_tokens)")
    elif spent + estimate > limit:
        question = (f"{step}: about ${estimate:.2f}, which brings this update to ${spent + estimate:.2f}, over the "
                    f"${limit:.2f} limit (handbook_update.spend_limit_usd)")
    else:
        question = ""
    if question and not approve(question):
        raise Stop(question + ".\n  Continue anyway: make handbook-update YEAR={year} YES=1".format(
            year=state["year"].replace("/", "_")))
    state["spent_usd"] = round(spent + (estimate or 0), 4)
    state.setdefault("spending", []).append({"step": step, "estimate_usd": estimate,
                                             "at": time.strftime("%Y-%m-%d %H:%M:%S")})
    save_state(state)
    _say(f"  $ {step}: about " + (f"${estimate:.2f}" if estimate is not None else "an unknown amount")
         + f" (update total so far ${state['spent_usd']:.2f} of ${limit:.2f})")


# --- checks ------------------------------------------------------------------------------------------------
def neo4j_reachable() -> tuple[bool, str]:
    uri = os.environ.get("NEO4J_URI")
    if not uri:
        return False, "NEO4J_URI is not set (.env)"
    parts = urlparse(uri)
    host, port = parts.hostname or "localhost", parts.port or 7687
    try:
        with socket.create_connection((host, port), timeout=3):
            return True, f"{parts.scheme}://{host}:{port}"
    except OSError:
        return False, f"nothing answers at {host}:{port} (start Neo4j Desktop, or resume the Aura instance)"


def _env() -> None:
    from campusyamu.knowledge_graph.handbook_prose import _load_env

    _load_env(None)


def stage_preflight(state: dict[str, Any], opts: dict[str, Any]) -> None:
    from campusyamu.core import llm

    _env()
    problems = []
    if not state.get("book"):
        problems.append("no handbook PDF given: start with BOOK=/path/to/the/new/handbook.pdf")
    elif not Path(state["book"]).is_file():
        problems.append(f"the handbook PDF is not at {state['book']} any more")
    for name in {llm.provider(), llm.embedding_provider()}:
        if not llm.available(name):
            problems.append(f"{llm.key_name(name)} is not set (.env)")
    if not opts.get("no_neo4j"):
        ok, detail = neo4j_reachable()
        if not ok:
            problems.append(f"Neo4j: {detail} (or NO_NEO4J=1 to load it later)")
    free = shutil.disk_usage(paths.DATA_DIR).free / 1e9
    if free < 1:
        problems.append(f"only {free:.1f} GB free disk space")
    if problems:
        raise Failed("preflight:\n  - " + "\n  - ".join(problems))
    _say("  ✓ preflight: keys, Neo4j" + (" (skipped)" if opts.get("no_neo4j") else "") + f", {free:.0f} GB free")


def stage_convert(state: dict[str, Any], opts: dict[str, Any]) -> None:
    from .handbook.convert import convert

    report = convert(state["book"])
    if report["academic_year"] != state["year"]:
        raise Failed(f"the book is for {report['academic_year']}, not {state['year']}")
    problems = report["body"].get("problems", []) + report["tables"]["problems"] + report["cutoffs"]["problems"]
    if problems and not opts.get("force"):
        raise Stop("the converter found problems (see report.md); fix them, or FORCE=1:\n  - " + "\n  - ".join(problems))
    _say(f"  ✓ converted in {report['seconds']} s: report {stage_dir(state['year']) / 'report.md'}")


def stage_verify(state: dict[str, Any], opts: dict[str, Any]) -> None:
    from .handbook import verify as v

    key = state["year"].replace("/", "_")
    if (stage_dir(state["year"]) / "verify.json").is_file() and not opts.get("reverify"):
        v.rescore(key)
        _say("  ✓ AI second reader: earlier answers re-checked (no new calls; REVERIFY=1 to read again)")
        return
    plan = v.verify(key, dry_run=True)
    model = settings.model("handbook_verify")
    estimate = cost(model, plan["estimate"]["input_tokens_about"], plan["estimate"]["output_tokens_about"])
    spend(state, f"AI second reader ({model}, {plan['estimate']['calls']} calls)", estimate, opts["approve"])
    _env()
    result = v.verify(key, progress=v._progress)
    found = sum(len(r["findings"]) for r in result["results"])
    _say(f"  ✓ AI second reader: {found} finding(s) for the review")


# --- the build folder ---------------------------------------------------------------------------------------
def make_build_root(state: dict[str, Any]) -> Path:
    """A project-shaped folder: new handbook, copies of what gets rebuilt, links to everything else."""

    data = publish.load_stage(state["year"])
    root = build_root(state["year"])
    if root.exists():
        shutil.rmtree(root)
    live = paths.PROJECT_ROOT
    (root / HANDBOOK).mkdir(parents=True)
    for path in (data["stage"] / "handbook").glob("*.md"):
        shutil.copy2(path, root / HANDBOOK / path.name)
    shutil.copy2(Path(data["sources"]["book"]), root / HANDBOOK / "student_handbook_english.pdf")
    ed = publish.new_edition(data)
    state["printed_total_intake"] = ed.pop("printed_total_intake", 0)
    edition.write(ed, root)
    for folder in (KG, TRAVEL):
        shutil.copytree(live / folder, root / folder)
    (root / REFERENCE).mkdir(parents=True)
    for path in (live / REFERENCE).iterdir():
        if path.name == "name_mappings.json":
            shutil.copy2(path, root / REFERENCE / path.name)          # pruned for the new edition
        else:
            (root / REFERENCE / path.name).symlink_to(path)
    for item in LINKED:
        (root / item).parent.mkdir(parents=True, exist_ok=True)
        (root / item).symlink_to(live / item)
    if (live / ".env").exists():
        (root / ".env").symlink_to(live / ".env")
    publish._save_previous(data)
    return root


def stage_rules(state: dict[str, Any], opts: dict[str, Any]) -> None:
    root = make_build_root(state)
    run_in(root, "campusyamu.knowledge_graph.source_registry")
    run_in(root, "campusyamu.knowledge_graph.parse_tables")
    graph_data = json.loads((root / KG / "graph_data.json").read_text(encoding="utf-8"))
    total = graph_data["validation_summary"]["intake_totals"]["course_total"]
    if state.get("printed_total_intake") and total != state["printed_total_intake"]:
        raise Failed(f"the table parser's intake total {total} is not the printed total {state['printed_total_intake']}")
    dropped = publish._prune_mappings(root)
    if dropped:
        _say(f"  ✓ name aliases dropped (courses gone): {', '.join(dropped)}")
    run_in(root, "campusyamu.knowledge_graph.normalize_names")
    run_in(root, "campusyamu.knowledge_graph.programme_requirements")
    run_in(root, "campusyamu.knowledge_graph.handbook_prose", "--refresh-deterministic")
    data = publish.load_stage(state["year"])
    carried = publish._carry_over(root, publish.previous_edition(data))
    if carried:
        run_in(root, "campusyamu.knowledge_graph.handbook_prose", "--refresh-deterministic")
    state["carried_over"] = carried
    ed = dict(edition.load(root))
    ed["checks"] = {"graph_counts": graph_data["validation_summary"]["counts"],
                    "intake_totals": graph_data["validation_summary"]["intake_totals"]}
    edition.write(ed, root)
    results = json.loads((root / KG / "al_rule_proposals.json").read_text(encoding="utf-8"))["results"]
    methods: dict[str, int] = {}
    for r in results:
        methods[r["extraction_method"]] = methods.get(r["extraction_method"], 0) + 1
    _say(f"  ✓ rules: {len(results)} sections; " + ", ".join(f"{n} {m.replace('_', ' ')}" for m, n in methods.items()))


def _open_units(root: Path) -> list[dict[str, Any]]:
    from campusyamu.knowledge_graph.handbook_prose import open_requests

    requests = json.loads((root / KG / "al_extraction_requests.json").read_text(encoding="utf-8"))["requests"]
    proposals = json.loads((root / KG / "al_rule_proposals.json").read_text(encoding="utf-8"))
    return open_requests(requests, proposals)


def needs_ai(root: Path) -> list[dict[str, Any]]:
    """Sections still without a usable rule. A rule only one model wrote ("unverified") that passes the
    automatic checks goes to your review instead of back to the AI (asking again rarely changes it)."""

    from . import rules_review

    open_units = _open_units(root)
    if not open_units:
        return []
    usable = {c.request_id for c in rules_review.cards(root)
              if c.review_status == "unverified" and c.rules and not c.blocked and c.status != "rejected"}
    return [u for u in open_units if u["id"] not in usable]


def _send_back_failing(root: Path) -> list[str]:
    from . import rules_review

    sent = []
    for card in rules_review.cards(root):
        if card.blocked and card.status != "rejected":
            rules_review.decide(card.request_id, "rejected", "failed the automatic checks: " +
                                "; ".join(i.message for i in card.issues if i.level == "blocking"), root, card=card)
            sent.append(card.title)
    return sent


def stage_ai_rules(state: dict[str, Any], opts: dict[str, Any]) -> None:
    root = build_root(state["year"])
    main_model = settings.get("handbook_update.extraction_model")
    second = settings.get("handbook_update.verifier_model")
    if not main_model or not second:
        raise Failed("set handbook_update.extraction_model and verifier_model in settings.yaml")
    for round_number in range(1, MAX_AI_ROUNDS + 1):
        open_units = needs_ai(root)
        if not open_units:
            break
        input_tokens = sum(INSTRUCTION_TOKENS + len(json.dumps(u)) // 4 for u in open_units)
        # about 1.3 attempts per section, for each of the two models; ~1,000 output tokens a call
        a = cost(main_model, int(input_tokens * 1.3), 1_300 * len(open_units))
        b = cost(second, int(input_tokens * 1.3), 1_300 * len(open_units))
        spend(state, f"AI rules for {len(open_units)} section(s) ({main_model} + {second})",
              None if a is None or b is None else a + b, opts["approve"])
        _env()
        _say(f"  AI rules, round {round_number}: " + ", ".join(u["section_number"] for u in open_units))
        run_in(root, "campusyamu.knowledge_graph.handbook_prose", "--propose", "--only-open", "--model", main_model,
               "--verifier-model", second, show=True)
        sent = _send_back_failing(root)
        if sent:
            _say("  ! failed the automatic checks, back to the AI: " + ", ".join(sent))
    still = needs_ai(root)
    if still:
        raise Stop(f"after {MAX_AI_ROUNDS} rounds these sections still have no acceptable rule: "
                   + ", ".join(u["section_number"] for u in still)
                   + ". Record an owner interpretation for them (data/reference/owner_interpretations.json), "
                     "then continue")
    _send_back_failing(root)
    if needs_ai(root):
        raise Stop("a rule failed the automatic checks; continue to send it back to the AI")


# --- the review (findings, AI rules, categories) ----------------------------------------------------------------
def findings(year: str) -> list[dict[str, Any]]:
    path = stage_dir(year) / "verify.json"
    if not path.is_file():
        return []
    out = []
    for result in json.loads(path.read_text(encoding="utf-8"))["results"]:
        for i, f in enumerate(result["findings"]):
            out.append({"id": f"{result['id']}#{i}", "page": result["page"], "title": result["title"], **f})
        if result.get("error"):
            out.append({"id": f"{result['id']}#failed", "page": result["page"], "title": result["title"],
                        "kind": "failed check", "item": result["id"], "extracted": "", "pdf": "",
                        "explanation": f"the AI could not check this page: {result['error'][:120]}"})
    return out


def _tokens(name: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z]+", name.casefold())
            if w not in {"and", "of", "the", "in", "new", "for", "with"}}


def _streams(requests: list[dict[str, Any]]) -> dict[str, str]:
    """Course code -> the handbook stream section its rules sit in (e.g. '2.2.4' Physical Science)."""

    out = {}
    for request in requests:
        stream = ".".join(str(request.get("section_number", "")).split(".")[:3])
        for target in request.get("candidate_target_ids", []):
            out.setdefault(target.removeprefix("course:"), stream)
    return out


def category_drafts(state: dict[str, Any]) -> dict[str, Any]:
    """Interest marks for courses that have none, copied from the most similar existing course: same stream
    first, then the share of the new name's (rarer) words it explains, with a bonus for a shared phrase."""

    import math

    root = build_root(state["year"])
    graph = json.loads((root / KG / "normalized_graph_data.json").read_text(encoding="utf-8"))
    known = json.loads(paths.COURSE_CATEGORIES.read_text(encoding="utf-8"))["courses"]
    new_streams = _streams(json.loads((root / KG / "al_extraction_requests.json").read_text(encoding="utf-8"))["requests"])
    previous = publish.previous_edition(publish.load_stage(state["year"]))
    old_streams = _streams(previous[0]) if previous else {}
    words = {code: _tokens(c["name"]) for code, c in known.items()}
    seen: dict[str, int] = {}
    for ws in words.values():
        for w in ws:
            seen[w] = seen.get(w, 0) + 1
    weight = lambda w: math.log((len(words) + 1) / (seen.get(w, 0) + 1)) + 1       # noqa: E731

    def phrases(name: str) -> set[tuple[str, str]]:
        ws = [w.rstrip("s") for w in re.findall(r"[a-z]+", name.casefold()) if w not in {"and", "of", "the", "in"}]
        return set(zip(ws, ws[1:]))

    def score(name: str, mine: set[str], code: str) -> float:
        covered = sum(weight(w) for w in mine & words[code]) / max(1e-9, sum(weight(w) for w in mine))
        return covered + (0.5 if phrases(name) & phrases(known[code]["name"]) else 0.0)

    drafts = {}
    for course in graph["courses"]:
        code, name = str(course["code"]), re.sub(r"\s*\(New\)\s*$", "", course["name"])
        if code in known:
            continue
        mine = _tokens(name)
        same_stream = [c for c in known if old_streams.get(c) and old_streams.get(c) == new_streams.get(code)]
        pool = same_stream if same_stream and max(score(name, mine, c) for c in same_stream) >= 0.3 else list(known)
        best = max(pool, key=lambda c: (score(name, mine, c), c))
        drafts[code] = {"name": name, "marks": dict(known[best]["marks"]),
                        "copied_from": f"{best} {known[best]['name']}"}
    return drafts


def review_status(state: dict[str, Any]) -> dict[str, Any]:
    from . import rules_review

    root = build_root(state["year"])
    acks = state.get("verify_acks", {})
    open_findings = [f for f in findings(state["year"]) if f["id"] not in acks]
    cards = rules_review.cards(root)
    known = json.loads(paths.COURSE_CATEGORIES.read_text(encoding="utf-8"))["courses"]
    drafts = {c: d for c, d in category_drafts(state).items() if c not in known}
    return {"findings": open_findings, "cards": cards,
            "pending_cards": [c for c in cards if c.status != "approved"], "categories": drafts}


def accept_category(code: str, draft: dict[str, Any]) -> None:
    path = paths.COURSE_CATEGORIES
    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw)
    data["courses"][code] = {"name": draft["name"], "marks": draft["marks"]}
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + ("\n" if raw.endswith("\n") else ""),
                    encoding="utf-8")


def print_card(card, number: int, total: int) -> None:
    print(f"\n{'=' * 78}\n[{number}/{total}] {card.title}   ({card.request_id}, now: {card.status})\n{'=' * 78}")
    print("HANDBOOK SAYS:")
    for line in card.text.splitlines():
        if line.strip():
            print(f"  | {line.strip()}")
    print("\nTHE RULE, AS THE APP WILL APPLY IT:")
    for line in card.plain:
        print(f"  {'   ' if line.startswith('    ') else '- '}{line.strip()}")
    if card.eligible or card.not_eligible:
        print("\nEXAMPLE STUDENTS (* = a subject this section does not list):")
        for s in card.eligible:
            print(f"  ✓ eligible:     {s}")
        for s in card.not_eligible:
            print(f"  ✗ not eligible: {s}")
    for issue in card.issues:
        mark = {"blocking": "⛔ CANNOT BE APPROVED", "warning": "⚠ check", "note": "ℹ"}[issue.level]
        print(f"\n  {mark}: {issue.message}")



def review_session(state: dict[str, Any]) -> None:
    """Ask you each open review item in the terminal: AI-reader findings, AI rules, new courses' categories.
    [s]kip leaves an item open; [q]uit stops the session (what you decided is kept)."""

    from . import rules_review as rr

    root = build_root(state["year"])
    acks = state.setdefault("verify_acks", {})
    status = review_status(state)
    if status["findings"]:
        print(f"\nPART 1 — AI SECOND READER: {len(status['findings'])} finding(s) to tick")
    for n, f in enumerate(status["findings"], 1):
        print(f"\n[{n}/{len(status['findings'])}] p.{f['page']} {f['title']} — {f['item']} ({f['kind']})")
        print(f"  data: {f['extracted'][:300]}\n  PDF:  {f['pdf'][:300]}\n  {f['explanation']}")
        answer = input("  [r]eal problem (fixed) / [o]k, not a problem / [s]kip / [q]uit? ").strip().lower()[:1]
        if answer == "q":
            return
        if answer in ("r", "o"):
            acks[f["id"]] = {"verdict": "real" if answer == "r" else "ok", "note": input("  note (optional)? ").strip()}
            save_state(state)
    pending = status["pending_cards"]
    if pending:
        print(f"\nPART 2 — RULES WRITTEN BY THE AI: {len(pending)} to decide")
    for number, card in enumerate(pending, 1):
        print_card(card, number, len(pending))
        choices = "[r]eject / [s]kip / [q]uit" if card.blocked else "[a]pprove / [r]eject / [s]kip / [q]uit"
        answer = input(f"\n{choices}? ").strip().lower()[:1]
        if answer == "q":
            return
        if answer == "a" and not card.blocked:
            rr.decide(card.request_id, "approved", "", root, card=card)
        elif answer == "r":
            rr.decide(card.request_id, "rejected", input("  why (optional)? ").strip(), root, card=card)
    if status["categories"]:
        print("\nPART 3 — INTEREST CATEGORIES OF NEW COURSES (marks 1-10; the highest is the main one)")
    for code, draft in status["categories"].items():
        marks = ", ".join(f"{k} {v}" for k, v in draft["marks"].items())
        print(f"\n  {code} {draft['name']}: {marks}\n  (copied from {draft['copied_from']})")
        answer = input("  [a]ccept / [s]kip (edit data/reference/course_categories.json yourself)? ")
        if answer.strip().lower().startswith("a"):
            accept_category(code, draft)


def _waiting_items(status: dict[str, Any]) -> list[str]:
    waiting = []
    if status["findings"]:
        waiting.append(f"{len(status['findings'])} AI-reader finding(s) to tick")
    if status["pending_cards"]:
        waiting.append(f"{len(status['pending_cards'])} AI rule(s) to approve")
    if status["categories"]:
        waiting.append(f"interest categories for {len(status['categories'])} new course(s) to confirm")
    return waiting


def stage_review(state: dict[str, Any], opts: dict[str, Any]) -> None:
    status = review_status(state)
    if _waiting_items(status) and opts.get("interactive", sys.stdin.isatty()):
        _say("\n  Your review (" + "; ".join(_waiting_items(status)) + "):")
        review_session(state)
        if any(c.status == "rejected" for c in review_status(state)["cards"]):
            raise GoBack("ai_rules", "you rejected a rule: back to the AI for it, then to your review")
        status = review_status(state)
    waiting = _waiting_items(status)
    if waiting:
        key = state["year"].replace("/", "_")
        raise Stop("waiting for your review: " + "; ".join(waiting)
                   + f"\n  run make handbook-update YEAR={key} in a terminal: it asks you each item there"
                   + f" (or make handbook-review YEAR={key})")
    _say("  ✓ review complete")


# --- build, tests, go live -----------------------------------------------------------------------------------
def stage_build(state: dict[str, Any], opts: dict[str, Any]) -> None:
    from campusyamu.core import llm
    from campusyamu.handbook_search import embeddings

    root = build_root(state["year"])
    run_in(root, "campusyamu.knowledge_graph.handbook_prose", "--refresh-deterministic")
    if _open_units(root):
        raise Stop("a rule is no longer accepted (it changed after the review); continue to redo the review")
    run_in(root, "campusyamu.knowledge_graph.build_graph")
    run_in(root, "campusyamu.knowledge_graph.graph_viewer",
           "--graph", str(root / KG / "knowledge_graph.json"), "--output", str(root / KG / "knowledge_graph_viewer.html"))
    run_in(root, "campusyamu.agents.travel_time.build_db")
    run_in(root, "campusyamu.handbook_search", "chunk")
    _say("  ✓ knowledge graph, viewer, travel times, search chunks")
    provider = llm.embedding_provider()

    class _Counter:
        pass

    counter = _Counter()
    counter.model = counter.cache_id = embeddings.cache_id(provider)          # type: ignore[attr-defined]
    chunks = embeddings.load_chunks(root / KG / "handbook_chunks.json")
    counts = embeddings.embed_chunks(chunks, counter, root / KG / "handbook_embeddings.json", dry_run=True)  # type: ignore[arg-type]
    if counts["to_embed"]:
        estimate = cost(settings.model("embedding", provider=provider), counts["approx_tokens"], 0)
        spend(state, f"search embeddings ({counts['to_embed']} new chunks)", estimate, opts["approve"])
        run_in(root, "campusyamu.handbook_search", "embed", show=True)
    _say(f"  ✓ search embeddings ({counts['cached']} reused, {counts['to_embed']} new)")


def stage_tests(state: dict[str, Any], opts: dict[str, Any]) -> None:
    root = build_root(state["year"])
    out = run_code(root, "from campusyamu.admin_panel.publish import record_reference_results as r; "
                         "import json; print(json.dumps(r()))")
    state["reference_results"] = json.loads(out.strip().splitlines()[-1])
    env = {**os.environ, "CAMPUSYAMU_HOME": str(root)}
    _say("  running the test suite on the staged build…")
    result = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], env=env,
                            cwd=paths.PROJECT_ROOT, capture_output=True, text=True)
    output = result.stdout + result.stderr
    summary = next((line for line in reversed(output.splitlines()) if line.startswith(("OK", "FAILED"))), "")
    failures = re.findall(r"^(?:FAIL|ERROR): (\S+)", output, re.M)
    state["tests"] = {"summary": summary, "failures": failures}
    if result.returncode != 0 and not opts.get("force"):
        raise Stop("tests failed on the staged build:\n  - " + "\n  - ".join(dict.fromkeys(failures))
                   + "\n  fix the cause (or FORCE=1), then continue")
    _say(f"  ✓ tests: {summary}")


def change_summary(state: dict[str, Any]) -> list[str]:
    """What students will notice, in a few lines."""

    from campusyamu.knowledge_graph.build_graph import load_graph
    from campusyamu.knowledge_graph.neo4j_export import stream_eligibility

    report = publish.load_stage(state["year"])["report"]
    lines = []
    courses = report.get("changes", {}).get("tables", {}).get("courses", {})
    if courses:
        lines += [f"new course: {c['code']} {c['course']} (intake {c['intake']})" for c in courses.get("added", [])]
        lines += [f"no longer offered: {c['code']} {c['course']}" for c in courses.get("removed", [])]
        lines.append(f"{len(courses.get('intake_changed', []))} intake change(s)")

    def ps(path: Path) -> set[str]:
        graph = load_graph(path)
        return {graph.nodes[r["target"]]["name"] for r in stream_eligibility(graph) if r["source"] == "stream:physical-science"}

    before, after = ps(paths.KNOWLEDGE_GRAPH), ps(build_root(state["year"]) / KG / "knowledge_graph.json")
    lines.append(f"a Physical Science student can apply for {len(before)} -> {len(after)} courses"
                 + (f"; no longer: {', '.join(sorted(before - after))}" if before - after else "")
                 + (f"; new: {', '.join(sorted(after - before))}" if after - before else ""))
    ref = state.get("reference_results", {}).get("reference_student")
    old = edition.checks().get("reference_student")
    if ref and old:
        lines.append(f"reference student: eligible {old['eligible']} -> {ref['eligible']}, "
                     f"not eligible {old['not_eligible']} -> {ref['not_eligible']}")
    lines.append(f"spent about ${state.get('spent_usd', 0):.2f} on paid steps")
    return lines


def stage_go_live(state: dict[str, Any], opts: dict[str, Any]) -> None:
    lines = change_summary(state)
    _say("\n  What changes for students:\n" + "\n".join(f"    - {x}" for x in lines))
    state["change_summary"] = lines
    if not opts.get("go_live") and not opts["approve"](f"Put {state['year']} live now (backup first)?"):
        raise Stop(f"ready to go live: make handbook-update YEAR={state['year'].replace('/', '_')} GO_LIVE=1")


def stage_swap(state: dict[str, Any], opts: dict[str, Any]) -> None:
    root = build_root(state["year"])
    live = paths.PROJECT_ROOT
    state["backup"] = str(publish.backup(f"before the {state['year']} update"))
    save_state(state)
    for folder in (HANDBOOK, KG, TRAVEL):
        target = live / folder
        for path in list(target.iterdir()):
            shutil.rmtree(path) if path.is_dir() else path.unlink()
        for path in (root / folder).iterdir():
            (shutil.copytree if path.is_dir() else shutil.copy2)(path, target / path.name)
    shutil.copy2(root / REFERENCE / "name_mappings.json", live / REFERENCE / "name_mappings.json")
    cut = publish.load_stage(state["year"])["report"]["cutoffs"]
    if cut["database"]["status"] == "new_year":
        rows = publish.import_cutoffs(Path(cut["file"]), paths.ZSCORE_DB)
        _say(f"  ✓ cut-offs {cut['year']} added to z_scores.db ({rows} courses)")
    _say(f"  ✓ {state['year']} is live (backup: {state['backup']})")


def stage_load(state: dict[str, Any], opts: dict[str, Any]) -> None:
    if opts.get("no_neo4j"):
        raise Stop("Neo4j was skipped (NO_NEO4J=1): when it runs, continue without NO_NEO4J to load it")
    _env()
    ok, detail = neo4j_reachable()
    if not ok:
        raise Stop(f"Neo4j: {detail}; then continue")
    live = paths.PROJECT_ROOT
    for module, args in (("campusyamu.handbook_search", ["load"]), ("campusyamu.knowledge_graph.neo4j_export", ["--push"]),
                         ("campusyamu.agents.travel_time.neo4j_load", [])):
        run_in(live, module, *args)
    _say("  ✓ Neo4j: handbook search, knowledge graph, travel times")


def stage_done(state: dict[str, Any], opts: dict[str, Any]) -> None:
    todo = ["try a sample student (the student API uses the new book from its next search)",
            f"commit when happy; keep {state.get('backup')} until the new year has run a while"]
    todo += publish._travel_todo(paths.PROJECT_ROOT)
    data = publish.load_stage(state["year"])
    if publish._arts_rules_wording_changed(data, paths.PROJECT_ROOT):
        todo.append("the Arts basket rules are worded differently: compare knowledge_graph/arts_rules.py with 2.2.1.1")
    state["todo"] = todo
    _say(f"\n{state['year']} update finished. Still for you:\n" + "\n".join(f"  - {x}" for x in todo))


STAGE_FUNCS: dict[str, Callable[[dict[str, Any], dict[str, Any]], None]] = {
    "preflight": stage_preflight, "convert": stage_convert, "verify": stage_verify, "rules": stage_rules,
    "ai_rules": stage_ai_rules, "review": stage_review, "build": stage_build, "tests": stage_tests,
    "go_live": stage_go_live, "swap": stage_swap, "load": stage_load, "done": stage_done}


# --- the driver ----------------------------------------------------------------------------------------------
def _ask(question: str) -> bool:
    if not sys.stdin.isatty():
        return False
    return input(f"\n  {question}\n  Continue? [y/N] ").strip().lower().startswith("y")


def run(*, book: str | Path | None = None, year: str | None = None, yes: bool = False, go_live: bool = False,
        force: bool = False, reverify: bool = False, no_neo4j: bool = False,
        funcs: dict[str, Callable] | None = None) -> dict[str, Any]:
    """Go through the stages from where the update stopped; returns the state (stage = where it waits)."""

    if book:
        from .handbook.book import Book

        year = Book.open(book).academic_year
    if not year:
        raise Failed("give BOOK= (to start) or YEAR= (to continue)")
    year = year.replace("_", "/")
    _env()                                            # keys (and Langfuse, for prices) also when resuming
    state = load_state(year) or {"year": year, "stage": STAGES[0], "spent_usd": 0.0}
    if book:
        state["book"] = str(Path(book).expanduser().resolve())
    if state["stage"] == "done" and not book:
        _say(f"{year}: the update is finished")
        return state
    if book and state["stage"] in ("done",):
        state.update(stage=STAGES[0], spent_usd=0.0)
    asked = {"used": False}

    def approve(question: str) -> bool:
        if yes and not asked["used"]:                 # YES=1 approves the first question of this run only
            asked["used"] = True
            return True
        return _ask(question)

    opts = {"approve": approve, "go_live": go_live, "force": force, "reverify": reverify, "no_neo4j": no_neo4j}
    funcs = funcs or STAGE_FUNCS
    _say(f"Handbook update {year}: from stage '{state['stage']}'")
    index, back = STAGES.index(state["stage"]), 0
    while index < len(STAGES):
        stage = STAGES[index]
        state["stage"] = stage
        save_state(state)
        try:
            funcs[stage](state, opts)
        except GoBack as jump:
            back += 1
            if back > MAX_AI_ROUNDS:
                state["waiting"] = f"stopped after {back - 1} returns to '{jump.stage}': {jump}"
                save_state(state)
                _say(f"\n⏸  {stage}: {state['waiting']}")
                return state
            _log(state, stage, f"back to {jump.stage}: {jump}")
            _say(f"\n  ↩ {jump}")
            index = STAGES.index(jump.stage)
            continue
        except Stop as stop:
            state["waiting"] = str(stop)
            _log(state, stage, f"waiting: {stop}")
            save_state(state)
            _say(f"\n⏸  {stage}: {stop}")
            return state
        except (Failed, publish.PublishError) as exc:
            state["waiting"] = f"failed: {exc}"
            _log(state, stage, f"failed: {exc}")
            save_state(state)
            raise
        _log(state, stage, "done")
        state.pop("waiting", None)
        index += 1
    state["stage"] = "done"
    save_state(state)
    return state


def status(year: str) -> str:
    state = load_state(year.replace("_", "/"))
    if not state:
        return f"no update for {year} (start: make handbook-update BOOK=…)"
    lines = [f"Handbook update {state['year']}: stage '{state['stage']}', spent about ${state.get('spent_usd', 0):.2f}"]
    if state.get("waiting"):
        lines.append(f"  waiting: {state['waiting']}")
    for entry in state.get("log", [])[-8:]:
        lines.append(f"  {entry['at']}  {entry['stage']:9} {entry['message'][:110]}")
    return "\n".join(lines)


__all__ = ["Failed", "STAGES", "Stop", "accept_category", "build_root", "category_drafts", "cost", "findings",
           "load_state", "price", "review_status", "run", "save_state", "spend", "status"]
