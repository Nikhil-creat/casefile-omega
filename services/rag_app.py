"""Hybrid retriever service (internal network only)."""
import hmac
import os

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from casefile.config import Settings
from casefile.rag import Retriever

app = FastAPI(title="casefile-rag")
retriever = Retriever(Settings().policy_dir)
TOKEN = os.environ["INTERNAL_TOKEN"]


class Query(BaseModel):
    query: str = Field(max_length=500)
    k: int = Field(default=3, ge=1, le=10)


class Claim(BaseModel):
    claim: str = Field(max_length=1000)
    chunk_id: str


def auth(token: str) -> None:
    if not hmac.compare_digest(token, TOKEN):
        raise HTTPException(401)


@app.get("/healthz")
def healthz():
    return {"status": "ok", "chunks": len(retriever.chunks)}


@app.post("/search")
def search(q: Query, x_internal_token: str = Header(default="")):
    auth(x_internal_token)
    return retriever.search(q.query, q.k)


@app.post("/entails")
def entails(c: Claim, x_internal_token: str = Header(default="")):
    auth(x_internal_token)
    return {"entailed": retriever.entails(c.claim, c.chunk_id)}
