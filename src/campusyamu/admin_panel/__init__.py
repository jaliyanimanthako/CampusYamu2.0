"""Admin panel: the yearly update of CampusYamu from a new UGC handbook.

Phase 0 (this package so far) is the handbook converter, `admin_panel.handbook`:

    PDF  ──► body Markdown         (track A, replaces the hand-made structured Markdown)
         ──► UGC table files       (track B: uni-codes, O/L + aptitude, intake annexes)
         ──► previous-year cut-offs (track C: Section 9 → a z_scores.db year)

Everything is written to a staging folder (data/staging/<academic year>/) with a report; nothing live
changes. `python -m campusyamu.admin_panel --help` lists the commands.
"""
