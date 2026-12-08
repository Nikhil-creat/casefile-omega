"""Hybrid retrieval: BM25 + hashed n-gram vectors, fused, reranked, with entailment checks.

The dense side uses deterministic hashed features (no model download). Swap `embed` for a
neural encoder and the reranker for a cross-encoder without changing the contracts.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from pathlib import Path

DIM = 256
_TOKEN = re.compile(r"[a-z0-9_]+")
STOP = set("the a an of to is in for and or on at by be from with as it this that".split())


def tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in STOP]


def embed(text: str) -> list[float]:
    v = [0.0] * DIM
    for word in tokens(text):
        for gram in [word] + [word[i:i + 3] for i in range(max(0, len(word) - 2))]:
            h = int.from_bytes(hashlib.blake2b(gram.encode(), digest_size=8).digest(), "big")
            v[h % DIM] += 1.0 if h >> 63 else -1.0
    norm = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / norm for x in v]


def cosine(a, b) -> float:
    return sum(x * y for x, y in zip(a, b))


def load_chunks(directory: str) -> list[dict]:
    chunks = []
    for path in sorted(Path(directory).glob("*.md")):
        for block in re.split(r"(?m)^## ", path.read_text())[1:]:
            title, _, body = block.partition("\n")
            chunk_id, _, heading = title.partition(" ")
            chunks.append({"chunk_id": chunk_id, "source": path.name, "heading": heading, "body": body.strip()})
    if not chunks:
        raise RuntimeError(f"no policy documents in {directory}")
    return chunks


class Retriever:
    def __init__(self, directory: str, store=None):
        self.pg = None
        self.chunks = load_chunks(directory)
        self.by_id = {c["chunk_id"]: c for c in self.chunks}
        self.docs = [Counter(tokens(c["heading"] + " " + c["body"])) for c in self.chunks]
        self.avg = sum(sum(d.values()) for d in self.docs) / len(self.docs)
        self.df = Counter(t for d in self.docs for t in d)
        self.vectors = [embed(c["heading"] + " " + c["body"]) for c in self.chunks]
        if store is not None and store.pg:
            schema = (Path(__file__).resolve().parents[1] / "migrations" / "003_pgvector.postgres.sql").read_text()
            for statement in filter(str.strip, schema.split(";")):
                store.q(statement)
            self.index_pgvector(store)
            self.pg = store

    def dense_rank(self, query: list[float]) -> list[int]:
        if self.pg is None:
            return sorted(range(len(self.chunks)), key=lambda i: -cosine(query, self.vectors[i]))
        position = {c["chunk_id"]: i for i, c in enumerate(self.chunks)}
        rows = self.pg.q("SELECT chunk_id FROM policy_chunks ORDER BY embedding <=> ?::vector, chunk_id LIMIT 20",
                         ("[" + ",".join(f"{x:.6f}" for x in query) + "]",))
        return [position[r[0]] for r in rows if r[0] in position]

    def bm25(self, query: list[str], i: int, k1=1.5, b=0.75) -> float:
        d, n, score = self.docs[i], len(self.docs), 0.0
        length = sum(d.values())
        for t in query:
            if t in d:
                idf = math.log(1 + (n - self.df[t] + .5) / (self.df[t] + .5))
                score += idf * d[t] * (k1 + 1) / (d[t] + k1 * (1 - b + b * length / self.avg))
        return score

    def search(self, query: str, k: int = 3) -> list[dict]:
        q, qv = tokens(query), embed(query)
        lexical = sorted(range(len(self.chunks)), key=lambda i: -self.bm25(q, i))
        dense = self.dense_rank(qv)
        fused = Counter()
        for ranking in (lexical, dense):
            for rank, i in enumerate(ranking[:10]):
                fused[i] += 1 / (60 + rank)

        def rerank(i):
            head = set(tokens(self.chunks[i]["heading"]))
            overlap = len(set(q) & set(self.docs[i])) / max(1, len(set(q)))
            return fused[i] + 0.05 * overlap + 0.05 * len(set(q) & head)

        best = sorted(fused, key=lambda i: (-rerank(i), i))[:k]
        return [{**self.chunks[i], "score": round(rerank(i), 5)} for i in best]

    def entails(self, claim: str, chunk_id: str, threshold: float = 0.6) -> bool:
        """Every number and most content words of the statement must appear in the cited chunk."""
        chunk = self.by_id.get(chunk_id)
        if not chunk:
            return False
        have = set(tokens(chunk["heading"] + " " + chunk["body"]))
        want = set(tokens(claim))
        if not want or {w for w in want if w.isdigit()} - have:
            return False
        return len(want & have) / len(want) >= threshold

    def index_pgvector(self, store) -> int:
        for c, v in zip(self.chunks, self.vectors):
            store.q("INSERT INTO policy_chunks VALUES (?,?,?,?::vector) ON CONFLICT (chunk_id) DO UPDATE SET "
                    "body=excluded.body, embedding=excluded.embedding",
                    (c["chunk_id"], c["source"], c["body"], "[" + ",".join(f"{x:.6f}" for x in v) + "]"))
        return len(self.chunks)


class RemoteRetriever:
    def __init__(self, url: str, token: str):
        import httpx

        self.client = httpx.Client(base_url=url, headers={"x-internal-token": token}, timeout=15)

    def search(self, query: str, k: int = 3):
        r = self.client.post("/search", json={"query": query, "k": k})
        r.raise_for_status()
        return r.json()

    def entails(self, claim: str, chunk_id: str):
        r = self.client.post("/entails", json={"claim": claim, "chunk_id": chunk_id})
        r.raise_for_status()
        return r.json()["entailed"]
