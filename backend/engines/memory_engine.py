import json
import os
import threading
from typing import List
import faiss
import numpy as np
from langchain_community.embeddings import HuggingFaceEmbeddings
from utils.logging_config import logger


class MemoryEngine:
    def __init__(self, index_path: str = "data/faiss_index.bin", metadata_path: str = "data/faiss_meta.json"):
        self.index_path = index_path
        self.metadata_path = metadata_path
        self.model = None
        self.index = None
        self.documents: List[str] = []
        self._is_loaded = False
        self._lock = threading.Lock()
        self.dimension = 384

    def _load_lazy(self):
        with self._lock:
            if self._is_loaded:
                return
            logger.info("Loading HuggingFace Embedding Model (all-MiniLM-L6-v2)...")
            self.model = HuggingFaceEmbeddings(model_name="all-MiniLM-L6-v2")

            if os.path.exists(self.index_path) and os.path.exists(self.metadata_path):
                try:
                    loaded_index = faiss.read_index(self.index_path)
                    with open(self.metadata_path, "r", encoding="utf-8") as f:
                        metadata = json.load(f)
                    if isinstance(metadata, list):
                        loaded_docs = metadata
                    elif isinstance(metadata, dict) and "documents" in metadata:
                        loaded_docs = metadata["documents"]
                    else:
                        loaded_docs = []

                    if loaded_index.ntotal == len(loaded_docs):
                        self.index = loaded_index
                        self.documents = loaded_docs
                    else:
                        logger.warning(
                            f"FAISS index/metadata desync ({loaded_index.ntotal} vs {len(loaded_docs)}); resetting index."
                        )
                        self.index = faiss.IndexFlatL2(self.dimension)
                        self.documents = []
                except Exception as exc:
                    logger.warning(f"Failed loading FAISS store ({exc}); initializing empty index.")
                    self.index = faiss.IndexFlatL2(self.dimension)
                    self.documents = []
            else:
                self.index = faiss.IndexFlatL2(self.dimension)
                self.documents = []

            self._is_loaded = True

    def add_documents(self, docs: List[str]):
        if not docs:
            return
        self._load_lazy()
        with self._lock:
            embeddings = self.model.embed_documents(docs)
            self.index.add(np.array(embeddings, dtype="float32"))
            self.documents.extend(docs)

    def search(self, query: str, k: int = 3) -> List[str]:
        self._load_lazy()
        with self._lock:
            if not self.documents or self.index.ntotal == 0:
                return []
            query_vector = self.model.embed_query(query)
            eff_k = min(k, len(self.documents))
            _, indices = self.index.search(np.array([query_vector], dtype="float32"), eff_k)

            results: List[str] = []
            for idx in indices[0]:
                if 0 <= idx < len(self.documents):
                    results.append(self.documents[idx])
            return results

    def save(self):
        with self._lock:
            if self.index is None:
                return
            for path in (self.index_path, self.metadata_path):
                parent = os.path.dirname(path)
                if parent:
                    os.makedirs(parent, exist_ok=True)
            faiss.write_index(self.index, self.index_path)
            with open(self.metadata_path, "w", encoding="utf-8") as f:
                json.dump({"documents": self.documents}, f, ensure_ascii=False, indent=2)

    def ingest_file(self, file_path: str) -> str:
        self._load_lazy()
        if not os.path.exists(file_path):
            return "File not found."

        text = ""
        ext = os.path.splitext(file_path)[1].lower()
        try:
            if ext in (".txt", ".md"):
                with open(file_path, "r", encoding="utf-8") as f:
                    text = f.read()
            elif ext == ".pdf":
                from pypdf import PdfReader

                reader = PdfReader(file_path)
                text = "\n".join((page.extract_text() or "") for page in reader.pages)
            else:
                return f"Unsupported file type: {ext}"

            if text.strip():
                chunks = [text[i : i + 500] for i in range(0, len(text), 500)]
                self.add_documents(chunks)
                return f"Ingested {len(chunks)} chunks from {os.path.basename(file_path)}."
            return "Empty file."
        except Exception as e:
            return f"Error ingesting file: {e}"


memory_engine = MemoryEngine()
