"""citekeeper — deterministic citation management for manuscripts.

Modules:
    common      io, normalisation, tokens, sentence splitting
    library     BibTeX / RIS / CSL-JSON ingestion and normalisation
    manuscript  paragraphs, citations, reference list, insertion and renumbering
    dedupe      duplicate detection with explainable merge decisions
    match       IDF-weighted claim -> reference matching
    format      GB/T 7714-2015, APA 7, IEEE, BibTeX, RIS
    check       consistency checks with stable codes
    build       the pipeline that writes /app/output
"""

__version__ = "1.0.0"
