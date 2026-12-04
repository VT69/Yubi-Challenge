"""Post-run PII scan shared by the S8 invariant and the end-to-end test.

The validator pass runs on text with machine-made numbers masked: decimals the run computes
(latencies, confidences) and hex digests or ids (sha256, call ids). Their digit runs pass a
checksum by chance and say nothing about PII. The exact raw-value check runs on the unmasked
text, so a real value from the input cannot hide behind the mask.
"""

import re

from argus.normalize.pii import find_pii

_MACHINE = re.compile(r"\d+\.\d+(?:[eE][-+]?\d+)?|(?<![0-9a-z])[0-9a-f]{16,}(?![0-9a-z])")


def validator_hits(text: str) -> list[str]:
    return [m.kind.value for m in find_pii(_MACHINE.sub("0.0", text))]


def leaked_values(text: str, raw_values: set[str]) -> list[str]:
    compact = text.replace(" ", "").replace("-", "").upper()
    return sorted(v for v in raw_values if v.upper() in compact)
