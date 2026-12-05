"""Deterministic TF-IDF RAG pipeline over markdown runbooks.

No external embedding service required: tokenization + TF-IDF + cosine similarity.
Supports metadata filtering (incident_type tags), source references,
and retrieval quality evaluation helpers.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

_WORD = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> List[str]:
    return _WORD.findall(text.lower())


@dataclass
class Chunk:
    id: str
    source: str  # filename
    title: str
    incident_types: List[str]
    text: str
    tokens: List[str]


_index_chunks: List[Chunk] = []
_doc_freq: Counter = Counter()
_num_docs: int = 0
_loaded_dir: Optional[str] = None


def _parse_runbook(path: Path) -> List[Chunk]:
    raw = path.read_text(encoding="utf-8", errors="ignore")
    lines = raw.splitlines()
    title = lines[0].lstrip("# ").strip() if lines else path.stem
    # Tags line: e.g. `Tags: high_cpu, ...` or front-matter-ish
    tags: List[str] = []
    for line in lines[:15]:
        m = re.match(r"\s*(tags?)\s*:\s*(.+)", line, re.IGNORECASE)
        if m:
            tags = [t.strip().lower() for t in m.group(2).split(",") if t.strip()]
    # Chunk by ## sections
    sections: List[str] = []
    current: List[str] = []
    for line in lines:
        if line.startswith("## ") and current:
            sections.append("\n".join(current).strip())
            current = [line]
        else:
            current.append(line)
    if current:
        sections.append("\n".join(current).strip())
    chunks: List[Chunk] = []
    for i, sec in enumerate(sections):
        if len(sec.strip()) < 20:
            continue
        chunks.append(
            Chunk(
                id=f"{path.name}::chunk{i}",
                source=path.name,
                title=title,
                incident_types=tags,
                text=sec[:2000],
                tokens=tokenize(sec),
            )
        )
    if not chunks:
        chunks.append(
            Chunk(id=f"{path.name}::chunk0", source=path.name, title=title, incident_types=tags, text=raw[:2000], tokens=tokenize(raw))
        )
    return chunks


def load_runbooks(runbook_dir: str = "app/rag/runbooks") -> int:
    global _index_chunks, _doc_freq, _num_docs, _loaded_dir
    # Resolve relative to repo root (cwd) and to this file
    candidates = [Path(runbook_dir)]
    here = Path(__file__).resolve()
    candidates.append(here.parent / "runbooks")
    candidates.append(Path.cwd() / runbook_dir)
    chosen = None
    for c in candidates:
        if c.exists() and c.is_dir() and list(c.glob("*.md")):
            chosen = c
            break
    if chosen is None:
        _index_chunks, _doc_freq, _num_docs = [], Counter(), 0
        return 0
    chunks: List[Chunk] = []
    for md in sorted(chosen.glob("*.md")):
        chunks.extend(_parse_runbook(md))
    df: Counter = Counter()
    for ch in chunks:
        for tok in set(ch.tokens):
            df[tok] += 1
    _index_chunks, _doc_freq, _num_docs = chunks, df, len(chunks)
    _loaded_dir = str(chosen)
    return len(chunks)


def _tfidf(query_tokens: List[str], chunk: Chunk) -> float:
    if not chunk.tokens or _num_docs == 0:
        return 0.0
    tf = Counter(chunk.tokens)
    total = len(chunk.tokens)
    qtf = Counter(query_tokens)
    score = 0.0
    for tok, qcount in qtf.items():
        if tok not in tf:
            continue
        idf = math.log((1 + _num_docs) / (1 + _doc_freq.get(tok, 0))) + 1.0
        score += (tf[tok] / total) * idf * (1 + math.log(1 + qcount))
    # Length normalization (cosine-ish): penalize very long chunks slightly
    score = score / (1 + 0.02 * (total / 100))
    return score


def search(query: str, top_k: int = 3, incident_type: Optional[str] = None) -> List[Dict[str, object]]:
    if not _index_chunks:
        load_runbooks()
    qtokens = tokenize(query)
    if not qtokens:
        return []
    scored = []
    for ch in _index_chunks:
        if incident_type:
            it = incident_type.lower()
            if ch.incident_types and it not in [t.lower() for t in ch.incident_types]:
                continue
        s = _tfidf(qtokens, ch)
        # Small boost when incident type matches tags exactly
        if incident_type and incident_type.lower() in [t.lower() for t in ch.incident_types]:
            s *= 1.5
        scored.append((s, ch))
    scored.sort(key=lambda x: x[0], reverse=True)
    out = []
    for score, ch in scored[: max(1, top_k)]:
        if score <= 0:
            continue
        out.append(
            {
                "id": ch.id,
                "source": ch.source,
                "title": ch.title,
                "incident_types": ch.incident_types,
                "text": ch.text,
                "score": round(float(score), 4),
            }
        )
    return out


def evaluate(queries: List[Dict[str, object]], top_k: int = 3) -> Dict[str, float]:
    """queries: [{query, expected_source or expected_incident_type}]. Returns hit-rate metrics."""
    if not queries:
        return {"hit_rate": 0.0, "n": 0}
    hits = 0
    for q in queries:
        res = search(str(q.get("query", "")), top_k=top_k)
        exp_src = q.get("expected_source")
        exp_type = q.get("expected_incident_type")
        hit = False
        for r in res:
            assert isinstance(r, dict)
            if exp_src and r.get("source") == exp_src:
                hit = True
            if exp_type and exp_type in (r.get("incident_types") or []):
                hit = True
        hits += 1 if hit else 0
    return {"hit_rate": hits / len(queries), "n": len(queries), "hits": hits}
