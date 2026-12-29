"""EAOP Knowledge Base domain package: document parsing, structured chunking, and ACL pre-filtering."""

from eaop_kb.acl import is_kb_accessible, is_document_accessible
from eaop_kb.chunker import ChunkResult, chunk_sections
from eaop_kb.parser import ParsedSection, compute_sha256, parse_document

__all__ = [
    "ChunkResult",
    "ParsedSection",
    "chunk_sections",
    "compute_sha256",
    "is_document_accessible",
    "is_kb_accessible",
    "parse_document",
]
