"""Measure and fit the page check on public question sets (SQuAD 1.1 and KorQuAD 1.0).

Real sub-queries often join several questions, so one, two or three questions about the same
article are merged into one keyword search. Each is scored twice: on the whole article (the
answers are there) and without every paragraph that holds an answer (same topic, answers
missing). Half of the articles fit the weights, the other half measure them.

    git clone --depth 1 https://github.com/rajpurkar/SQuAD-explorer
    git clone --depth 1 https://github.com/korquad/korquad.github.io
    pip install -e ".[benchmark]"
    python benchmarks/calibrate.py SQuAD-explorer/dataset/dev-v1.1.json \
        korquad.github.io/dataset/KorQuAD_v1.0_dev.json

Add --model to compare with multilingual-e5-small (downloads 135 MB once).
"""

from __future__ import annotations

import json
import random
import re
import sys

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score

from fanout_explorer.coverage import (
    ANSWERED,
    MISSING,
    WEIGHTS,
    Lookup,
    chance,
    content_words,
    pick,
)
from fanout_explorer.passages import pack


def squash(text: str) -> str:
    return re.sub(r"\W", "", text.lower())


def collect(paths: list[str], embedder=None) -> np.ndarray:
    random.seed(5)
    rows, article = [], 0
    for korean, path in enumerate(paths):
        with open(path, encoding="utf-8") as file:
            articles = json.load(file)["data"]
        for item in articles:
            article += 1
            passages, origin = [], []
            for number, paragraph in enumerate(item["paragraphs"]):
                for passage in pack([("", paragraph["context"])]):
                    passages.append(passage)
                    origin.append(number)
            questions = [(n, q) for n, p in enumerate(item["paragraphs"]) for q in p["qas"]]
            lookups = [Lookup(passage, item["title"].replace("_", " ")) for passage in passages]
            plain = [squash(passage.text) for passage in passages]
            vectors = embedder.passages([p.text for p in passages]) if embedder else None
            for merged in (1, 2, 3):
                for _ in range(8):
                    if len(questions) < merged:
                        continue
                    chosen = random.sample(questions, merged)
                    text = " ".join(question["question"] for _, question in chosen)
                    words = list(content_words(text))
                    if not words:
                        continue
                    near = (
                        embedder.questions([" ".join(words)])[0] @ vectors.T if embedder else None
                    )
                    holds = [
                        any(
                            origin[i] == gold
                            or any(squash(a["text"]) in plain[i] for a in question["answers"])
                            for gold, question in chosen
                        )
                        for i in range(len(passages))
                    ]
                    for label in (1, 0):
                        left = [i for i in range(len(passages)) if label or not holds[i]]
                        if len(left) < 4:
                            continue
                        _, covered = pick(words, [lookups[i] for i in left])
                        close = near[left].max() if embedder else 0.0
                        rows.append(
                            (article, korean, merged, label, len(covered) / len(words), close)
                        )
    return np.array(rows, float)


def report(name: str, score: np.ndarray, limit: float, data: np.ndarray, test: np.ndarray) -> None:
    print(name)
    for group, mask in (
        ("all", test),
        ("1 question", test & (data[:, 2] == 1)),
        ("2 questions", test & (data[:, 2] == 2)),
        ("3 questions", test & (data[:, 2] == 3)),
        ("English", test & (data[:, 1] == 0)),
        ("Korean", test & (data[:, 1] == 1)),
    ):
        said, truth = score[mask] >= limit, data[mask, 3] == 1
        print(
            f"  {group:12} AUC {roc_auc_score(truth, score[mask]):.3f}  "
            f"right {np.mean(said == truth):.1%}  "
            f"missing taken for answered {said[~truth].mean():.1%}"
        )


def fit(data: np.ndarray, columns: list[int], train: np.ndarray) -> LogisticRegression:
    model = LogisticRegression(C=100, max_iter=5000)
    return model.fit(data[train][:, columns], data[train, 3])


def main() -> None:
    embedder = None
    if "--model" in sys.argv:
        from embed import E5Embedder, download_model

        embedder = E5Embedder(download_model())
    data = collect([path for path in sys.argv[1:] if not path.startswith("--")], embedder)
    articles = np.unique(data[:, 0])
    np.random.default_rng(3).shuffle(articles)
    train = np.isin(data[:, 0], articles[: len(articles) // 2])
    test = ~train
    print(f"{len(articles)} articles, {train.sum()} checks to fit, {test.sum()} to measure\n")

    score = np.array([chance(share) for share in data[:, 4]])
    report("Word match (what the app uses)", score, 0.5, data, test)
    yes, no, label = score >= ANSWERED, score < MISSING, data[:, 3]
    print(
        f"  'Answered' is right {label[test & yes].mean():.1%}, "
        f"'Missing' is right {1 - label[test & no].mean():.1%}, "
        f"'Weak' is {np.mean(~yes[test] & ~no[test]):.1%} of all"
    )
    words = fit(data, [4], train)
    print(f"  fitted {words.coef_[0][0]:.2f} {words.intercept_[0]:.2f}, in use {WEIGHTS}\n")
    if embedder:
        report("Similarity of 0.80 or more", data[:, 5], 0.80, data, test)
        both = fit(data, [4, 5], train).predict_proba(data[:, [4, 5]])[:, 1]
        report("\nWord match and similarity together", both, 0.5, data, test)


if __name__ == "__main__":
    main()
