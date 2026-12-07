"""Deterministic objective verifiers for House & Screening deliverables."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class VerificationResult:
    passed: bool
    score: float  # 0.0 to 1.0
    matched: List[str] = field(default_factory=list)
    missing: List[str] = field(default_factory=list)
    forbidden_hits: List[str] = field(default_factory=list)
    summary: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed": self.passed,
            "score": round(self.score, 4),
            "matched": self.matched,
            "missing": self.missing,
            "forbidden_hits": self.forbidden_hits,
            "summary": self.summary,
        }


def verify_submission(submission: str, verifier_cfg: Dict[str, Any]) -> VerificationResult:
    """Evaluate a task submission deterministically against required & forbidden tokens/patterns.

    Supported verifier_cfg fields:
    - required_tokens: list of exact substrings (case-insensitive) that MUST appear
    - required_patterns: list of regex patterns that MUST match
    - forbidden_tokens: list of substrings that MUST NOT appear (e.g. decoy/invalid values)
    - min_score_to_pass: float in [0, 1], default 0.75
    """
    text = (submission or "").strip()
    if not text:
        return VerificationResult(
            passed=False,
            score=0.0,
            missing=list(verifier_cfg.get("required_tokens", [])),
            summary="No submission recorded.",
        )

    low = text.lower()
    req_tokens = list(verifier_cfg.get("required_tokens") or [])
    req_any_groups = list(verifier_cfg.get("required_any_of") or [])
    req_patterns = list(verifier_cfg.get("required_patterns") or [])
    forb_tokens = list(verifier_cfg.get("forbidden_tokens") or [])
    threshold = float(verifier_cfg.get("min_score_to_pass", 0.75))

    matched: List[str] = []
    missing: List[str] = []
    for tok in req_tokens:
        tlow = tok.lower()
        alt = tlow[5:] if tlow.startswith("clue:") else None
        # Also match the RHS value if token has KEY=VALUE and value is distinctive (>= 5 chars)
        val_alt = None
        if alt and "=" in alt:
            rhs = alt.split("=", 1)[1].strip()
            if len(rhs) >= 5:
                val_alt = rhs
        if tlow in low or (alt and alt in low) or (val_alt and val_alt in low):
            matched.append(tok)
        else:
            missing.append(tok)

    for grp in req_any_groups:
        opts = [str(o) for o in grp]
        if any(o.lower() in low for o in opts):
            matched.append(opts[0])
        else:
            missing.append(" OR ".join(opts))

    for pat in req_patterns:
        if re.search(pat, text, flags=re.IGNORECASE):
            matched.append(f"re:{pat}")
        else:
            missing.append(f"re:{pat}")

    forbidden_hits: List[str] = []
    for tok in forb_tokens:
        tlow = tok.lower()
        if tlow not in low:
            continue
        esc = re.escape(tlow)
        neg_pattern = (
            rf"(?:reject(?:ed|ing)?|ignore(?:d|ing)?|not|avoid(?:ed|ing)?|exclude(?:d|ing)?|no)\s+{esc}"
            rf"|{esc}\s+(?:rejected|ignored|decoy|excluded|invalid)"
        )
        total_occ = len(re.findall(esc, low))
        neg_occ = len(re.findall(neg_pattern, low))
        if total_occ > neg_occ:
            forbidden_hits.append(tok)

    total_checks = len(req_tokens) + len(req_any_groups) + len(req_patterns)
    if total_checks == 0:
        base_score = 1.0 if len(text) >= 20 else 0.3
    else:
        base_score = len(matched) / total_checks

    penalty = min(0.5, 0.25 * len(forbidden_hits))
    final_score = max(0.0, round(base_score - penalty, 4))
    passed = final_score >= threshold and len(forbidden_hits) == 0

    summary = (
        f"Score {final_score*100:.0f}% ({len(matched)}/{max(1, total_checks)} constraints matched"
        + (f", {len(forbidden_hits)} forbidden hit(s)" if forbidden_hits else "")
        + ")."
    )
    return VerificationResult(
        passed=passed,
        score=final_score,
        matched=matched,
        missing=missing,
        forbidden_hits=forbidden_hits,
        summary=summary,
    )
