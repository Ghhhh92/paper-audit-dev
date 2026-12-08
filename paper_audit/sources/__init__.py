"""外部文献源与参考文献核验。"""

from .base import BibRecord, HttpClient, SourceError
from .resolver import arxiv_lookup, bib_to_crossref, datacite_lookup, enabled_source_names, search_extra

__all__ = ["BibRecord", "HttpClient", "SourceError", "arxiv_lookup", "bib_to_crossref", "datacite_lookup",
           "enabled_source_names", "search_extra"]
