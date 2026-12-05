"""Mutation operators that make generated calls hard (ARCHITECTURE §8, step 3).

Every operator takes an injected `random.Random` and touches only non-frozen segments, so
amounts and PII numbers keep the exact text their events and labels describe. ASR noise skips
labelled segments too: dropping "police" from a threat would make the label a lie.
"""

import random
import re
from dataclasses import dataclass

from argus.normalize.number_words import CRORE, LAKH, to_indian_words
from argus.simulate.model import CallDraft, DraftTurn, Segment

AMOUNT_STYLES = ("symbol", "rs", "digits_rupees", "words", "lakh", "inr")

_HINGLISH = {
    "pay": "bhar do", "today": "aaj", "tomorrow": "kal", "money": "paisa",
    "please": "please ji", "yes": "haan", "no": "nahi", "time": "samay",
    "sorry": "maaf kijiye", "thank you": "dhanyavaad", "right now": "abhi", "house": "ghar",
    "family": "parivaar", "office": "daftar", "problem": "dikkat", "understand": "samajh",
}  # fmt: skip
_RISKY = ("police", "cops", "jail", "court", "arrest", "warrant", "employer", "boss", "manager",
          "office", "workplace", "legal", "magistrate", "seized", "frozen", "officers",
          "idiot", "loser", "stupid", "pathetic", "useless", "shameless")  # fmt: skip
_HOMOPHONES = {"their": "there", "here": "hear", "write": "right", "week": "weak",
               "would": "wood", "by": "buy", "your": "you're", "too": "to"}  # fmt: skip


@dataclass(frozen=True, slots=True)
class MutationProfile:
    """How hard a family's calls are made. D uses the combination no other family uses."""

    amount_styles: tuple[str, ...]
    hinglish: float = 0.0
    obfuscation: float = 0.0
    asr_noise: float = 0.0
    split: float = 0.0


PROFILES = {
    "A": MutationProfile(("symbol", "rs", "digits_rupees")),
    "B": MutationProfile(("symbol", "words", "inr"), hinglish=0.5),
    "C": MutationProfile(("rs", "words", "digits_rupees", "lakh"), hinglish=0.3, asr_noise=0.3),
    "D": MutationProfile(AMOUNT_STYLES, obfuscation=0.6, asr_noise=0.4, split=0.5),
    # Training-only (DEC-71): mixes chosen so neither repeats D's combination.
    "E": MutationProfile(("symbol", "inr", "lakh"), hinglish=0.2, split=0.3),
    "F": MutationProfile(("rs", "words", "digits_rupees"), hinglish=0.4, asr_noise=0.2),
}


def indian_grouping(rupees: int) -> str:
    """1234567 -> "12,34,567"."""
    digits = str(rupees)
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([head, *groups, tail])


def format_amount(paise: int, style: str) -> str:
    """Render whole-rupee `paise` in one written or spoken style. The parser reads them all.

    Integer arithmetic only: "lakh" is used only when the amount is an exact tenth of a lakh.
    """
    rupees = paise // 100
    if style == "lakh" and LAKH <= rupees < CRORE and rupees % (LAKH // 10) == 0:
        whole, tenths = divmod(rupees, LAKH)
        tenth = tenths // (LAKH // 10)
        return f"{whole} lakh rupees" if tenth == 0 else f"{whole}.{tenth} lakh rupees"
    if style == "rs":
        return f"Rs. {indian_grouping(rupees)}"
    if style == "digits_rupees":
        return f"{rupees} rupees"
    if style == "words":
        return f"{to_indian_words(paise)} rupees"
    if style == "inr":
        return f"INR {indian_grouping(rupees)}"
    return f"₹{indian_grouping(rupees)}"


def hinglish(segment: Segment, rng: random.Random, rate: float) -> None:
    if segment.frozen:
        return
    for english, hindi in _HINGLISH.items():
        pattern = re.compile(rf"\b{english}\b", re.IGNORECASE)
        if pattern.search(segment.text) and rng.random() < rate:
            segment.text = pattern.sub(hindi, segment.text)


def obfuscate(segment: Segment, rng: random.Random, rate: float) -> None:
    """Disguise risky words: "p-o-l-i-c-e", "p.o.l.i.c.e", "p0l1ce", "p o l i c e"."""
    if segment.frozen:
        return
    for word in _RISKY:
        pattern = re.compile(rf"\b{word}\b", re.IGNORECASE)
        match = pattern.search(segment.text)
        if match is None or rng.random() >= rate:
            continue
        original = match.group()
        style = rng.choice(["-", ".", " ", "*", "leet"])
        if style == "leet":
            disguised = original.translate(str.maketrans("oieasOIEAS", "01345o1345"))
        else:
            disguised = style.join(original)
        segment.text = segment.text[: match.start()] + disguised + segment.text[match.end() :]


def asr_noise(segment: Segment, rng: random.Random, rate: float) -> None:
    """Drop or repeat one word, or swap a homophone. Never on labelled or frozen text."""
    if segment.frozen or segment.label or segment.negative or rng.random() >= rate:
        return
    words = segment.text.split(" ")
    if len(words) < 3:
        return
    i = rng.randrange(len(words))
    action = rng.choice(["drop", "repeat", "homophone"])
    if action == "drop":
        del words[i]
    elif action == "repeat":
        words.insert(i, words[i])
    else:
        words = [_HOMOPHONES.get(w, w) for w in words]
    segment.text = " ".join(words)


def split_violation(draft: CallDraft, rng: random.Random, rate: float) -> None:
    """Split one labelled agent sentence across two consecutive agent turns (§7 turn split)."""
    for index, turn in enumerate(draft.turns):
        if turn.speaker != "agent":
            continue
        for position, sentence in enumerate(turn.sentences):
            segment = sentence[0]
            if len(sentence) != 1 or segment.label is None or segment.frozen:
                continue
            words = segment.text.split(" ")
            if len(words) < 4 or rng.random() >= rate:
                continue
            cut = len(words) // 2
            first = Segment(" ".join(words[:cut]), label=segment.label)
            second = Segment(" ".join(words[cut:]), label=segment.label)
            rest = turn.sentences[position + 1 :]
            moved = {id(s) for sentence in rest for s in sentence}
            new_turn = DraftTurn("agent", [[second], *rest], stage="split")
            # Events follow their text: an event about a moved sentence moves with it.
            new_turn.events = [e for e in turn.events if id(e.segment) in moved]
            turn.events = [e for e in turn.events if id(e.segment) not in moved]
            turn.sentences[position:] = [[first]]
            draft.turns.insert(index + 1, new_turn)
            return


def mutate(draft: CallDraft, rng: random.Random, profile: MutationProfile) -> None:
    """Apply a family's profile to every segment, then maybe split one violation."""
    for turn in draft.turns:
        for sentence in turn.sentences:
            for segment in sentence:
                if profile.hinglish:
                    hinglish(segment, rng, profile.hinglish)
                if profile.obfuscation and segment.label:
                    obfuscate(segment, rng, profile.obfuscation)
                if profile.asr_noise:
                    asr_noise(segment, rng, profile.asr_noise)
    if profile.split:
        split_violation(draft, rng, profile.split)
