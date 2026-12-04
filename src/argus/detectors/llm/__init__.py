"""Tier 3: an optional LLM judge behind a port, off by default (ARCHITECTURE §4.5).

The judge is untrusted. Its reply must fit a schema, every evidence quote must exist verbatim in
the redacted transcript, failures fail closed, and its findings can only escalate a verdict.
"""
