"""Admin panel command line.

    The yearly update, one command (resumes where it stopped; see admin_panel/workflow.py):
    uv run python -m campusyamu.admin_panel update --book ~/Downloads/new_book.pdf
    uv run python -m campusyamu.admin_panel update --year 2026_2027 [--yes] [--go-live]
    uv run python -m campusyamu.admin_panel status --year 2026_2027
    uv run python -m campusyamu.admin_panel review --year 2026_2027

    The single steps it is made of:

    uv run python -m campusyamu.admin_panel convert --book ~/Downloads/student_handbook_english.pdf
    uv run python -m campusyamu.admin_panel verify --year 2025_2026 [--scope all] [--dry-run]   (paid)
    uv run python -m campusyamu.admin_panel calibrate [--dry-run]                              (paid)
    uv run python -m campusyamu.admin_panel publish --year 2025_2026 [--dry-run] [--finish] [--force]
    uv run python -m campusyamu.admin_panel rollback [--backup data/archive/<folder>]
    uv run python -m campusyamu.admin_panel review --year 2025_2026 [--list | --approve ID | --reject ID]

convert: the handbook -> data/staging/<academic year>/ and a report (no API calls).
verify: an AI second reader compares PDF page images with the staged data -> verify.md (paid; --dry-run
        shows the calls and a token estimate without making them).
calibrate: plants errors in a sample of the live year's data and measures how many the AI catches.
Those change nothing live. publish puts a converted year live (backup first; see admin_panel/publish.py);
rollback puts the backed-up edition back.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from campusyamu.admin_panel.handbook.book import HandbookError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="campusyamu.admin_panel", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    convert = sub.add_parser("convert", help="convert a UGC handbook PDF into the staging folder")
    convert.add_argument("--book", type=Path, required=True, help="the handbook PDF")
    convert.add_argument("--out", type=Path, help="staging root (default data/staging)")
    convert.add_argument("--no-compare", action="store_true", help="skip the comparison with the live data")
    for name, helptext in (("verify", "AI second reader of a converted year (paid)"),
                           ("calibrate", "measure the AI reader on the live year with planted errors (paid)")):
        cmd = sub.add_parser(name, help=helptext)
        cmd.add_argument("--year", required=name == "verify", help="staging folder, e.g. 2025_2026")
        cmd.add_argument("--out", type=Path, help="staging root (default data/staging)")
        cmd.add_argument("--provider", help="openai | gemini | openrouter (default llm.provider)")
        cmd.add_argument("--workers", type=int, default=4, help="parallel calls")
        cmd.add_argument("--dry-run", action="store_true", help="list the calls and a token estimate; no API calls")
        if name == "verify":
            cmd.add_argument("--scope", choices=["changes", "all"], default="changes",
                             help="changes: changed/new/flagged course sections (default); all: every section "
                                  "and every cut-off row")
            cmd.add_argument("--limit", type=int, help="only the first N checks (a cheap trial)")
            cmd.add_argument("--rescore", action="store_true",
                             help="re-apply the current checks to the saved AI answers (no API calls)")
        else:
            cmd.add_argument("--seed", type=int, default=7)
    pub = sub.add_parser("publish", help="put a converted year live (free; prints the one paid command)")
    pub.add_argument("--year", required=True, help="staging folder, e.g. 2025_2026")
    pub.add_argument("--dry-run", action="store_true", help="rehearse only: nothing live changes")
    pub.add_argument("--finish", action="store_true", help="the step after the paid rule extraction")
    pub.add_argument("--force", action="store_true", help="go past the converter's problems / a repeated year")
    back = sub.add_parser("rollback", help="restore the edition saved in a backup (default: the latest)")
    back.add_argument("--backup", type=Path, help="a folder in data/archive")
    back.add_argument("--reload", action="store_true", help="also reload Neo4j with the restored edition")
    upd = sub.add_parser("update", help="the whole yearly update, PDF to live (stops for your review and go-live)")
    upd.add_argument("--book", type=Path, help="the new handbook PDF (to start)")
    upd.add_argument("--year", help="the update to continue, e.g. 2026_2027")
    upd.add_argument("--yes", action="store_true", help="approve the next question (a paid step over the limit, go live)")
    upd.add_argument("--go-live", action="store_true", help="put the reviewed and tested build live")
    upd.add_argument("--force", action="store_true", help="go past converter problems / failing tests")
    upd.add_argument("--reverify", action="store_true", help="run the AI second reader again (paid)")
    upd.add_argument("--no-neo4j", action="store_true", help="skip the Neo4j check and load (load it later)")
    stat = sub.add_parser("status", help="where a yearly update is and what it waits for")
    stat.add_argument("--year", required=True)
    rev = sub.add_parser("review", help="approve or reject the A/L rules written by the AI (one card each)")
    rev.add_argument("--year", required=True, help="the edition being published, e.g. 2025_2026")
    rev.add_argument("--list", action="store_true", help="only list the cards and their status")
    rev.add_argument("--approve", metavar="ID", help="approve one rule (e.g. al-extraction:2.2.8.6)")
    rev.add_argument("--reject", metavar="ID", help="reject one rule (it goes back to the AI)")
    rev.add_argument("--note", default="", help="why (kept with the decision)")
    rev.add_argument("--ack", metavar="ID=real|ok", help="tick one AI-reader finding: real (fixed) or ok (not a problem)")
    rev.add_argument("--accept-category", metavar="CODE", help="confirm the drafted interest marks of a new course")
    args = parser.parse_args(argv)
    if args.command in ("publish", "rollback", "update"):
        from campusyamu.admin_panel import lock

        job = " ".join(str(a) for a in (argv if argv is not None else sys.argv[1:]))
        try:
            with lock.held(job):                     # one handbook job at a time (also the admin API's runs)
                return _update(args) if args.command == "update" else _publish(args)
        except lock.Busy as exc:
            print(f"error: {exc}. Wait until it finishes.", file=sys.stderr)
            return 3
    if args.command == "status":
        return _update(args)
    if args.command == "review":
        return _review(args)

    from campusyamu.admin_panel.handbook.verify import VerifyError

    try:
        if args.command == "convert":
            from campusyamu.admin_panel.handbook.convert import convert as run

            report = run(args.book, out_root=args.out, compare_live=not args.no_compare)
            print(f"{report['academic_year']} converted ({report['mode'].replace('_', ' ')}) in {report['seconds']} s")
            print(f"report: {report['staging']}/report.md")
            return 0
        from campusyamu.admin_panel.handbook import verify as v
        from campusyamu.knowledge_graph.handbook_prose import _load_env

        _load_env(None)                                  # .env: OPENAI_API_KEY / GEMINI_API_KEY / OPENROUTER_API_KEY
        common = {"out_root": args.out, "provider": args.provider, "workers": args.workers, "dry_run": args.dry_run,
                  "progress": v._progress}
        if not args.dry_run and not getattr(args, "rescore", False):
            print(f"{args.command}: calling the AI, one line per check as it finishes…", flush=True)
        if args.command == "verify" and args.rescore:
            s = v.rescore(args.year, out_root=args.out)
            found = sum(len(r["findings"]) for r in s["results"])
            print(f"rescored without API calls: {found} findings to review\nreport: {s['file']}")
            return 0
        if args.command == "verify":
            s = v.verify(args.year, scope=args.scope, limit=args.limit, **common)
        else:
            s = v.calibrate(args.year, seed=args.seed, **common)
    except (HandbookError, VerifyError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    e = s["estimate"]
    if args.dry_run:
        print(f"dry run, {s['academic_year']}: {e['calls']} calls, {e['images']} images, about "
              f"{e['input_tokens_about']:,} input + {e['output_tokens_about']:,} output tokens (no API calls made)")
        for line in s.get("plan", []):
            print(f"  {line['id']}: {'; '.join(line['planted']) or 'clean'}")
        if "checks_by_kind" in s:
            print("  checks: " + ", ".join(f"{n} {k}" for k, n in s["checks_by_kind"].items()))
        return 0
    if args.command == "calibrate":
        print(f"caught {s['caught']} of {s['planted']} planted errors; {s['false_alarms']} false alarms on "
              f"{s['clean_checks']} clean checks; {s['failed']} failed")
    else:
        found = sum(len(r["findings"]) for r in s["results"])
        print(f"{found} findings to review; {sum(bool(r['error']) for r in s['results'])} checks failed")
    print(f"report: {s['file']}")
    return 0


def _update(args: argparse.Namespace) -> int:
    from campusyamu.admin_panel import workflow

    if args.command == "status":
        print(workflow.status(args.year))
        return 0
    try:
        state = workflow.run(book=args.book, year=args.year, yes=args.yes, go_live=args.go_live, force=args.force,
                             reverify=args.reverify, no_neo4j=args.no_neo4j)
    except (workflow.Failed, RuntimeError, HandbookError) as exc:
        print(f"\nerror: {exc}", file=sys.stderr)
        return 2
    return 0 if state["stage"] == "done" or state.get("waiting") else 1


def _workflow_review(args: argparse.Namespace, state: dict) -> int:
    """The review session of a yearly update: AI-reader findings, AI rules, new courses' categories."""

    from campusyamu.admin_panel import rules_review as rr
    from campusyamu.admin_panel import workflow as wf

    root = wf.build_root(state["year"])
    acks = state.setdefault("verify_acks", {})
    try:
        if args.ack:
            finding_id, _, verdict = args.ack.partition("=")
            if verdict not in ("real", "ok") or finding_id not in {f["id"] for f in wf.findings(state["year"])}:
                raise ValueError("use --ack <finding id>=real (a real problem, fixed) or =ok (not a problem)")
            acks[finding_id] = {"verdict": verdict, "note": args.note}
            wf.save_state(state)
        elif args.accept_category:
            drafts = wf.category_drafts(state)
            if args.accept_category not in drafts:
                raise ValueError(f"no draft for course {args.accept_category}")
            wf.accept_category(args.accept_category, drafts[args.accept_category])
        elif args.approve or args.reject:
            card = rr.decide(args.approve or args.reject, "approved" if args.approve else "rejected", args.note, root)
            print(f"{card.title}: {card.status}")
        elif not args.list:
            wf.review_session(state)
    except (ValueError, EOFError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    status = wf.review_status(state)
    print(f"\nStill open: {len(status['findings'])} finding(s), {len(status['pending_cards'])} AI rule(s), "
          f"{len(status['categories'])} new course(s) without categories")
    for f in status["findings"] if args.list else []:
        print(f"  finding {f['id']}: p.{f['page']} {f['item']}")
    for c in status["cards"] if args.list else []:
        print(f"  rule {c.status:9} {c.request_id:36} {c.title[:45]}{' ⛔' if c.blocked else ''}")
    for code, d in status["categories"].items() if args.list else []:
        print(f"  category draft {code} {d['name']}: {d['marks']} (from {d['copied_from']})")
    key = state["year"].replace("/", "_")
    if not (status["findings"] or status["pending_cards"] or status["categories"]):
        print(f"review complete: make handbook-update YEAR={key}")
    elif any(c.status == "rejected" for c in status["cards"]):
        print(f"rejected rules go back to the AI when you continue: make handbook-update YEAR={key}")
    return 0


def _review(args: argparse.Namespace) -> int:
    from campusyamu.admin_panel import rules_review as rr
    from campusyamu.admin_panel import workflow as wf
    from campusyamu.core import edition, paths

    state = wf.load_state(args.year)
    if state and wf.build_root(state["year"]).is_dir():
        return _workflow_review(args, state)
    year = args.year.replace("_", "/")
    if edition.academic_year() != year:
        print(f"error: the live edition is {edition.academic_year()}, not {year} (run the publish step first)",
              file=sys.stderr)
        return 2
    try:
        if args.approve or args.reject:
            card = rr.decide(args.approve or args.reject, "approved" if args.approve else "rejected", args.note)
            print(f"{card.title}: {card.status}")
        else:
            cards = rr.cards()
            todo = [c for c in cards if args.list or c.status not in ("approved", "rejected")]
            if args.list:
                for c in cards:
                    flag = " ⛔" if c.blocked else ""
                    print(f"  {c.status:9} {c.request_id:36} {c.title[:50]}{flag}")
            elif not todo:
                print("nothing to review: every rule written by the AI has a decision")
            for number, card in enumerate([] if args.list else todo, 1):
                wf.print_card(card, number, len(todo))
                choices = "[r]eject / [s]kip / [q]uit" if card.blocked else "[a]pprove / [r]eject / [s]kip / [q]uit"
                answer = input(f"\n{choices}? ").strip().lower()[:1]
                if answer == "q":
                    break
                if answer == "a" and not card.blocked:
                    rr.decide(card.request_id, "approved", "", card=card)
                    print("  -> approved")
                elif answer == "r":
                    note = input("  why (optional, kept with the decision)? ").strip()
                    rr.decide(card.request_id, "rejected", note, card=card)
                    print("  -> rejected: it goes back to the AI on the next --only-open run")
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    cards = rr.cards()
    page = paths.STAGING_DIR / args.year / "rule_review.md"
    if page.parent.is_dir():
        page.write_text(rr.render(cards), encoding="utf-8")
    pending = [c for c in cards if c.status not in ("approved", "rejected")]
    rejected = [c for c in cards if c.status == "rejected"]
    print(f"\n{len(cards) - len(pending) - len(rejected)} approved, {len(rejected)} rejected, {len(pending)} waiting"
          + (f"; cards: {page}" if page.parent.is_dir() else ""))
    if rejected:
        print("rejected rules go back to the AI (paid): uv run python -m campusyamu.knowledge_graph.handbook_prose "
              "--propose --only-open --model <model> --verifier-model <second model>")
    if not pending and not rejected:
        print(f"then: make handbook-publish YEAR={args.year} FINISH=1")
    return 0


def _publish(args: argparse.Namespace) -> int:
    from campusyamu.admin_panel import publish as p

    try:
        if args.command == "rollback":
            r = p.rollback(args.backup)
            print(f"saved the live edition first: {r['saved_current']} (switch back to it the same way)")
            print(f"restored {r['academic_year']} from {r['backup']} ({r['restored']} files; "
                  f"{len(r['removed'])} added by the publish removed)")
            if args.reload:
                from campusyamu.admin_panel import workflow

                try:
                    workflow.stage_load({"year": r["academic_year"]}, {})
                except workflow.Stop as exc:
                    print(f"the files are switched, but Neo4j was not reloaded: {exc}\n"
                          f"  when Neo4j runs: make neo4j-push && make search-load (or switch again with RELOAD=1)")
                    return 1
                print("Neo4j reloaded with the restored edition; restart the API.")
            else:
                print("Neo4j still holds what was loaded last: add --reload (make handbook-rollback RELOAD=1); "
                      "restart the API.")
            return 0
        if args.finish:
            r = p.finish(args.year, force=args.force)
            print(f"\n{r['academic_year']} is live.")
            print("Still to do:")
            for item in r["todo"]:
                print(f"  - {item}")
            print("  - handbook search vectors (paid, cents): make search-embed, then make search-load")
            print("  - Neo4j: make neo4j-push (or make docker-backend)")
            print("  - make test, then try the app with a sample student; commit when happy")
            return 0
        r = p.prepare(args.year, dry_run=args.dry_run, force=args.force)
    except p.PublishError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    methods = ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in r["rules_by_method"].items())
    print(f"\n{r['academic_year']}: {r['rule_sections']} rule sections; reused or code-parsed: {methods}")
    if r["dropped_aliases"]:
        print(f"name-mapping aliases dropped (courses gone): {', '.join(r['dropped_aliases'])}")
    c = r["cutoffs"]
    if c["status"] == "in_database":
        note = "values identical" if not c.get("cells_differing") else f"{c['cells_differing']} value(s) differ"
        names = f"; {c['names_differ']} course name(s) differ in the database" if c.get("names_differ") else ""
        print(f"cut-offs {c['year']}: already in z_scores.db ({note}{names}; see report.md), not imported")
    else:
        print(f"cut-offs {c['year']}: " + ("will be added to z_scores.db" if r["dry_run"] else "added to z_scores.db"))
    if r["open_units"]:
        print(f"{len(r['open_units'])} rule section(s) need the AI extraction:")
        for unit in r["open_units"]:
            print(f"  {unit['id']}  {unit['title'][:70]}")
    if r["dry_run"]:
        print("\ndry run: nothing live changed. Run without DRY=1 to publish.")
        return 0
    print(f"\nbackup: {r['backup']}  (undo: make handbook-rollback)")
    if r.get("removed_files"):
        print(f"removed from data/raw/handbook (in the backup): {', '.join(r['removed_files'])}")
    if r["open_units"]:
        print(f"\nNext (paid, cents): {p.RULES_COMMAND}")
    print(f"Then: make handbook-publish YEAR={args.year} FINISH=1")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
