import os
from collections import Counter
from functools import lru_cache
from hashlib import sha256
from math import log
from pathlib import Path

import numpy as np
import onnxruntime as ort
from sqlalchemy import text as sql
from tokenizers import Padding, Tokenizer, Truncation

from app.db import engine

MODEL = Path(
    os.getenv(
        "BGE_DIR",
        "E:/ai_models/modelscope_cache/models/BAAI--bge-m3/snapshots/master/onnx",
    )
)


@lru_cache(1)
def encoder():
    tok = Tokenizer.from_file(str(MODEL / "tokenizer.json"))
    tok.padding = Padding(pad_id=1, pad_token="<pad>")
    tok.truncation = Truncation(max_length=128)
    tok = tok.compile()
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    session = ort.InferenceSession(
        str(MODEL / "model.onnx"), opts, providers=["CPUExecutionProvider"]
    )
    return tok, session


def encode(items):
    tok, session = encoder()
    batch = tok.encode_batch(items)
    data = {
        k: np.array([getattr(x, a) for x in batch], dtype=np.int64)
        for k, a in [
            ("input_ids", "ids"),
            ("attention_mask", "attention_mask"),
            ("token_type_ids", "type_ids"),
        ]
    }
    vectors = session.run(
        None, {node.name: data[node.name] for node in session.get_inputs()}
    )[0]
    if vectors.ndim == 3:
        vectors = vectors[:, 0, :]
    if vectors.shape != (len(items), 1024):
        raise ValueError("向量维度异常")
    return (vectors / np.linalg.norm(vectors, axis=1, keepdims=True)).tolist()


@lru_cache(1)
def catalog():
    with engine.connect() as c:
        return c.execute(
            sql(
                "select code,kind,description,aliases,indexed from metadata order by code"
            )
        ).all()


def index():
    pending = []
    for row in catalog():
        doc = " ".join([row.description, *row.aliases])
        ver = sha256(("bge-m3:cls:" + doc).encode()).hexdigest()
        if row.indexed != ver:
            pending.append((row.code, doc, ver))
    for i in range(0, len(pending), 8):
        batch = pending[i : i + 8]
        vectors = encode([d for _, d, _ in batch])
        with engine.begin() as c:
            c.execute(
                sql(
                    "update metadata set embedding=cast(:v as vector),indexed=:rev where code=:k"
                ),
                [
                    dict(k=k, v=str(v), rev=r)
                    for (k, d, r), v in zip(batch, vectors, strict=True)
                ],
            )
    catalog.cache_clear()
    retrieve.cache_clear()
    print("indexed", len(pending))


def words(s):
    s = s.lower().replace(" ", "")
    return Counter([*s, *(a + b for a, b in zip(s, s[1:]))])


def rank(query, rows, dense):
    docs = {r.code: words(r.description + " ".join(r.aliases)) for r in rows}
    avg = sum(d.total() for d in docs.values()) / len(rows)
    scores = Counter()
    exact = Counter()
    terms = words(query)
    for t in terms:
        df = sum(t in doc for doc in docs.values())
        idf = log((len(rows) + 1) / (df + 0.5))
        for k, d in docs.items():
            if t in d:
                scores[k] += (
                    idf * d[t] * 2.2 / (d[t] + 1.2 * (0.25 + 0.75 * d.total() / avg))
                )
    for row in rows:
        exact[row.code] = sum(len(a) for a in row.aliases if a.lower() in query.lower())
    fused = Counter()
    for candidates, weight in [
        ([k for k, v in exact.most_common() if v], 3),
        ([k for k, v in scores.most_common(20)], 1),
        (dense, 1),
    ]:
        for pos, k in enumerate(candidates, 1):
            fused[k] += weight / (60 + pos)
    by_id = {r.code: r for r in rows}
    strong = any(exact.values())
    return [by_id[k] for k, v in fused.most_common()], strong


@lru_cache(256)
def retrieve(text: str):
    rows = catalog()
    v = str(encode([text])[0])
    result = {}
    with engine.connect() as c:
        for kind in ("field", "rule"):
            dense = c.scalars(
                sql(
                    "select code from metadata where kind=:kind and embedding is not null order by embedding <=> cast(:v as vector) limit 20"
                ),
                dict(kind=kind, v=v),
            ).all()
            if not dense:
                raise ValueError("请先建立本地知识索引")
            result[kind] = rank(text, [r for r in rows if r.kind == kind], dense)
    field_rows, field_strong = result["field"]
    rule_rows, rule_strong = result["rule"]
    fields = field_rows[:8]
    return dict(
        fields=[r.code for r in fields],
        definitions=[r.code + ": " + r.description for r in fields],
        rules=[r.description for r in rule_rows[:5]],
        weak=not (field_strong or rule_strong),
    )


if __name__ == "__main__":
    index()
