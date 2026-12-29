"""s3bib - the S3 (Semantic Similarity Score) bibliometric method as a library.

S3 project and code: https://github.com/AI-Growth-Lab/s3-bibliometric
Step-by-step guide: https://ai-growth-lab.github.io/s3-bibliometric/
Paper: https://doi.org/10.1016/j.jbusres.2026.116582
"""
from .pipeline import S3Config, S3Result, run_s3, load_papers, set_seed
from .questions import QUESTIONS, Answer
from .models import EMBEDDING_MODELS, DEFAULT_MODEL
from .scopus import enrich_citations, ScopusAccessError
from .usage import count_usage

__all__ = ["S3Config", "S3Result", "run_s3", "load_papers", "set_seed", "QUESTIONS", "Answer",
           "EMBEDDING_MODELS", "DEFAULT_MODEL", "enrich_citations", "ScopusAccessError",
           "count_usage"]
__version__ = "0.21.0"
