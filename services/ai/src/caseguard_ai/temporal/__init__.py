"""The temporal data layer (#275, PRD §10 option (b), FR-TEMP-1..6).

Curated section histories are written as YAML (``curation``), validated and upserted into
``corpus.amendment_events`` and ``corpus.section_versions`` (``store``), and queried by date
(``store.as_of``). ``graph.build`` turns the events into amendment edges (FR-GRAPH-2).
The curation format and the checking a real history needs: ``docs/engineering/temporal-curation.md``.
"""
