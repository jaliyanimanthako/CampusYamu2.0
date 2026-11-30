# Frozen 2024/25 handbook inputs (test fixture)

The parser tests (rule extraction, programme requirements, search chunking, course cards) check behaviour on
known handbook text, so they read this copy instead of the live `data/raw/handbook`, which changes every year
when a new book is published. `name_mappings.json` is the mapping file as it was for this edition (publishing
a later year drops aliases of courses that are gone). The PDF is a placeholder: the tests read only the
Markdown. Do not update these files when a new edition goes live.
