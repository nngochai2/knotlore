"""Shared label and indexes, but the SOURCE_FILE and curated-orphan queries left as they are."""
from shared import *
sink = make(lambda q: rewrite(q, scans=False))
