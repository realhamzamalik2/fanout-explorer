"""Benchmark only: multilingual-e5-small as an 8-bit ONNX file on CPU."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import numpy as np

REPO = "intfloat/multilingual-e5-small"
BASE_URL = f"https://huggingface.co/{REPO}/resolve/main/onnx"
MODEL_FILE = "model_qint8_avx512_vnni.onnx"
TOKENIZER_FILE = "tokenizer.json"
MAX_TOKENS = 384


class ModelMissing(RuntimeError):
    """The embedding model is not on disk and could not be downloaded."""


def model_dir() -> Path:
    """Folder that holds the model. Set FANOUT_MODEL_DIR to move it, for example to drive D."""
    custom = os.environ.get("FANOUT_MODEL_DIR")
    return Path(custom) if custom else Path.home() / ".cache" / "fanout-explorer"


def model_ready(folder: Path | None = None) -> bool:
    folder = folder or model_dir()
    return all((folder / name).is_file() for name in (MODEL_FILE, TOKENIZER_FILE))


def download_model(
    folder: Path | None = None, progress: Callable[[str], None] | None = None
) -> Path:
    """Fetch the model once (about 135 MB). Each file is moved into place only when complete."""
    import httpx

    folder = folder or model_dir()
    folder.mkdir(parents=True, exist_ok=True)
    for name in (TOKENIZER_FILE, MODEL_FILE):
        target = folder / name
        if target.is_file():
            continue
        if progress:
            progress(f"Downloading {name}")
        partial = target.with_suffix(target.suffix + ".part")
        try:
            with httpx.stream(
                "GET", f"{BASE_URL}/{name}", follow_redirects=True, timeout=60
            ) as answer:
                answer.raise_for_status()
                with partial.open("wb") as out:
                    for block in answer.iter_bytes(1 << 20):
                        out.write(block)
        except (httpx.HTTPError, OSError) as error:
            partial.unlink(missing_ok=True)
            raise ModelMissing(
                f"Could not download {name}: {error}. Get it from {BASE_URL}/{name} "
                f"and save it in {folder}, or run with --matcher words."
            ) from error
        partial.replace(target)
    return folder


class E5Embedder:
    """Turns text into 384-number vectors. Similar meaning gives a higher dot product."""

    name = "multilingual-e5-small (int8, CPU)"

    def __init__(self, folder: Path | None = None, threads: int | None = None):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        folder = folder or model_dir()
        if not model_ready(folder):
            raise ModelMissing(f"No model in {folder}. Run: fanout setup")
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads or max(1, (os.cpu_count() or 2) // 2)
        options.log_severity_level = 3
        self._session = ort.InferenceSession(
            str(folder / MODEL_FILE), options, providers=["CPUExecutionProvider"]
        )
        self._inputs = {item.name for item in self._session.get_inputs()}
        self._tokenizer = Tokenizer.from_file(str(folder / TOKENIZER_FILE))
        self._tokenizer.enable_truncation(MAX_TOKENS)
        self._tokenizer.enable_padding(pad_id=1, pad_token="<pad>")

    def _encode(self, texts: list[str], batch: int = 16) -> np.ndarray:
        if not texts:
            return np.zeros((0, 384), dtype=np.float32)
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        rows = np.zeros((len(texts), 384), dtype=np.float32)
        for start in range(0, len(order), batch):
            chosen = order[start : start + batch]
            encoded = self._tokenizer.encode_batch([texts[i] for i in chosen])
            ids = np.array([item.ids for item in encoded], dtype=np.int64)
            mask = np.array([item.attention_mask for item in encoded], dtype=np.int64)
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self._inputs:
                feed["token_type_ids"] = np.zeros_like(ids)
            hidden = self._session.run(None, feed)[0]
            weights = mask[..., None].astype(np.float32)
            pooled = (hidden * weights).sum(1) / weights.sum(1)
            rows[chosen] = pooled / np.linalg.norm(pooled, axis=1, keepdims=True)
        return rows

    def questions(self, texts: list[str]) -> np.ndarray:
        return self._encode([f"query: {text}" for text in texts])

    def passages(self, texts: list[str]) -> np.ndarray:
        return self._encode([f"passage: {text}" for text in texts])
