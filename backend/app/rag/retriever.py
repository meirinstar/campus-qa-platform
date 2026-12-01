"""
混合检索引擎：向量检索（ChromaDB）+ 关键词检索（BM25）
支持本地 ChromaDB 和远程 HTTP ChromaDB

BM25 索引的一致性设计（重要）：
BM25 是纯内存结构，Chroma 是持久化的。如果只在进程内维护 BM25，会出两个问题：
1. 服务重启后 BM25 为空 → 混合检索静默退化成纯向量检索；
2. 索引写入方（Celery worker）与查询方（API 进程）不是同一个进程 → API 永远看不到新文档。

因此这里把 Chroma 集合自身的 metadata 当作"索引版本号"：
- 每次 add/delete 都 modify(index_version + 1)；
- 查询前按 TTL（默认 5s）比对版本，发现变化就从 Chroma 全量重建 BM25。
代价是重建是 O(N)，对小规模教务知识库（几千 chunk）可接受；
若未来上到十万级，应换成增量索引或独立搜索引擎。
"""
import logging
import os
import time

import chromadb
from chromadb.config import Settings as ChromaSettings
from rank_bm25 import BM25Okapi
from app.core.config import get_settings

settings = get_settings()
logger = logging.getLogger(__name__)

# 版本号存放位置：Chroma 集合 metadata 的一个自定义键
_VERSION_KEY = "index_version"


def _tokenize(text: str) -> list[str]:
    """中文 BM25 切分：单字 + 相邻二字（bigram）。

    纯单字切分会把「重修」拆成「重」「修」，强信号被稀释，
    于是短条款永远排不过长篇培养方案（表格 chunk 动辄上千字，单字覆盖广，
    BM25 的长度归一化压不住）。加入 bigram 后「重修」作为一个整体参与打分。
    索引与查询必须共用本函数，否则会重现 TfidfVectorizer 词表漂移那类问题。
    """
    s = text.replace(" ", "")
    tokens = list(s)
    tokens.extend(s[i : i + 2] for i in range(len(s) - 1))
    return tokens


class HybridRetriever:
    """混合检索器：向量相似度 + BM25 关键词，RRF 融合"""

    def __init__(self):
        self._client = None
        self._collection = None
        self._bm25 = None
        self._chunks_meta: list[dict] = []
        # 当前进程的 BM25 对应哪个索引版本；None 表示尚未加载
        self._local_version: str | None = None
        self._last_version_check: float = 0.0

    def _get_client(self):
        """获取 ChromaDB 客户端（本地持久化模式）"""
        if settings.chroma_persist_path:
            chroma_path = settings.chroma_persist_path
        else:
            chroma_path = os.path.join(
                os.path.dirname(__file__), "..", "..", "..", "chroma_data"
            )
        chroma_path = os.path.abspath(chroma_path)
        os.makedirs(chroma_path, exist_ok=True)

        # 本地开发直接使用 PersistentClient，避免 HTTP 连接问题
        return chromadb.PersistentClient(
            path=chroma_path,
            settings=ChromaSettings(anonymized_telemetry=False),
        )

    @property
    def client(self):
        if self._client is None:
            self._client = self._get_client()
        return self._client

    @property
    def collection(self):
        if self._collection is None:
            try:
                self._collection = self.client.get_collection("knowledge_base")
            except Exception:
                self._collection = self.client.create_collection(
                    "knowledge_base",
                    metadata={"hnsw:space": "cosine"},
                )
        return self._collection

    # ------------------------------------------------------------------
    # 索引版本管理
    # ------------------------------------------------------------------

    def _fresh_collection(self):
        """
        重新取一次集合句柄

        为什么不能直接用 self.collection 读版本号：
        Chroma 的 collection 对象会把 metadata 缓存在客户端内存里，
        另一个进程 modify 之后，本进程的旧句柄仍然读到旧版本 —— 版本号就形同虚设。
        重新 get_collection 才会真正回源读取。
        """
        try:
            return self.client.get_collection("knowledge_base")
        except Exception:
            return self.collection

    def _store_version(self) -> str:
        """读取向量库当前的索引版本号（读不到就视为 0）"""
        try:
            meta = self._fresh_collection().metadata or {}
            return str(meta.get(_VERSION_KEY, "0"))
        except Exception:
            return "0"

    def _bump_store_version(self) -> str | None:
        """
        写入后把版本号 +1，让其它进程（以及重启后的自己）能感知到变化

        注意：Chroma 的 modify 是整体替换 metadata。目前集合的向量空间等配置
        已存在 collection.configuration 里，metadata 只剩自定义键，因此这里是安全的；
        若未来还要保留其它 metadata 键，需要一并带上。
        """
        try:
            collection = self._fresh_collection()
            version = str(int((collection.metadata or {}).get(_VERSION_KEY, "0")) + 1)
            collection.modify(metadata={_VERSION_KEY: version})
            self._collection = collection
            return version
        except Exception as exc:
            logger.warning(f"更新索引版本号失败（跨进程刷新将不可用）: {exc}")
            return None

    def reload_from_store(self) -> int:
        """从向量库全量重建 BM25 索引（冷启动、跨进程变更时调用）"""
        try:
            data = self.collection.get(include=["documents", "metadatas"])
        except Exception as exc:
            logger.error(f"从向量库加载索引失败: {exc}")
            self._chunks_meta = []
            self._rebuild_bm25()
            self._local_version = self._store_version()
            return 0

        ids = data.get("ids") or []
        documents = data.get("documents") or []
        metadatas = data.get("metadatas") or []

        self._chunks_meta = [
            self._make_item(chunk_id, content, meta or {})
            for chunk_id, content, meta in zip(ids, documents, metadatas)
        ]
        self._rebuild_bm25()
        self._local_version = self._store_version()
        return len(self._chunks_meta)

    def ensure_fresh(self, force: bool = False) -> None:
        """确保本进程的 BM25 索引与向量库一致"""
        now = time.monotonic()
        if force or self._local_version is None:
            self.reload_from_store()
            self._last_version_check = now
            return

        ttl = getattr(settings, "index_version_ttl", 5.0)
        if now - self._last_version_check < ttl:
            return
        self._last_version_check = now

        if self._store_version() != self._local_version:
            logger.info("检测到索引版本变化，重建 BM25")
            self.reload_from_store()

    # ------------------------------------------------------------------
    # 写入
    # ------------------------------------------------------------------

    def add_documents(
        self,
        doc_id: str,
        chunks: list[str],
        embeddings: list[list[float]],
        chunk_metadatas: list[dict] = None,
    ):
        """
        将文档分块添加到向量库和 BM25 索引

        Args:
            doc_id: 文档 ID
            chunks: 文本块列表
            embeddings: 对应的向量列表
            chunk_metadatas: 每个块的元数据列表（包含 title/source/format/page 等）
        """
        if not chunks:
            return

        # 添加到 ChromaDB（含完整 metadata：文件名、格式、页码等）
        chunk_ids = [f"{doc_id}_chunk_{i}" for i in range(len(chunks))]

        if chunk_metadatas and len(chunk_metadatas) == len(chunks):
            # 使用传入的完整 metadata（Chroma 不接受 None 值，先过滤掉空值）
            metadatas = [
                {
                    **{k: v for k, v in meta.items() if v is not None},
                    "doc_id": doc_id,
                    "chunk_idx": i,
                }
                for i, meta in enumerate(chunk_metadatas)
            ]
        else:
            # 回退：最小 metadata
            metadatas = [{"doc_id": doc_id, "chunk_idx": i} for i in range(len(chunks))]

        self.collection.add(
            ids=chunk_ids,
            embeddings=embeddings,
            documents=chunks,
            metadatas=metadatas,
        )

        # 更新本进程的 BM25 索引
        self._chunks_meta.extend(
            self._make_item(chunk_ids[i], chunks[i], metadatas[i])
            for i in range(len(chunks))
        )
        self._rebuild_bm25()

        # 同步版本号，让其它进程下次查询时重建
        new_version = self._bump_store_version()
        self._local_version = new_version or self._store_version()

    def delete_documents(self, doc_id: str):
        """删除文档的所有分块"""
        try:
            results = self.collection.get(
                where={"doc_id": doc_id},
                include=["metadatas"],
            )
            if results["ids"]:
                self.collection.delete(ids=results["ids"])
        except Exception:
            pass

        self._chunks_meta = [
            c for c in self._chunks_meta if c["doc_id"] != doc_id
        ]
        self._rebuild_bm25()

        new_version = self._bump_store_version()
        self._local_version = new_version or self._store_version()

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------

    def search(
        self, query: str, top_k: int = 5, filters: dict | None = None
    ) -> list[dict]:
        """
        混合检索：RRF 融合向量和 BM25 结果

        Args:
            filters: 元数据过滤条件，支持
                - doc_type: str | list[str]  只检索指定类型（regulation/program/notice）
                - grade: str                 学生年级，用于过滤 grade_years 不含该年级的文档

        过滤策略的取舍：
        - 向量侧用 Chroma 原生 where（doc_type 是标量，可用 $in），无额外成本
        - grade_years 是 "2023,2024" 这样的多值字符串，Chroma 不支持包含查询，
          因此对融合结果做 Python 后置过滤；代价是被过滤后可能不足 top_k 条，
          换来的是不必为每个年级维护独立集合
        """
        from app.rag.embeddings import get_embedding_service

        # 保证 BM25 与向量库一致（跨进程 / 重启场景）
        self.ensure_fresh()

        embedding_service = get_embedding_service()

        # 有过滤条件时多召回一些，避免过滤后结果过少
        recall_n = top_k * 4 if filters else top_k * 2

        where = None
        if filters and filters.get("doc_type"):
            dt = filters["doc_type"]
            where = {"doc_type": {"$in": dt if isinstance(dt, list) else [dt]}}

        query_embedding = embedding_service.embed_query(query)
        vector_results = self.collection.query(
            query_embeddings=[query_embedding],
            n_results=recall_n,
            include=["documents", "metadatas", "distances"],
            **({"where": where} if where else {}),
        )

        bm25_results = []
        if self._bm25:
            tokenized_query = _tokenize(query)
            bm25_scores = self._bm25.get_scores(tokenized_query)
            ranked_indices = sorted(
                range(len(bm25_scores)),
                key=lambda i: bm25_scores[i],
                reverse=True,
            )[:recall_n]
            for idx in ranked_indices:
                if bm25_scores[idx] > 0:
                    meta = self._chunks_meta[idx]
                    bm25_results.append({
                        "chunk_id": meta["chunk_id"],
                        "doc_id": meta["doc_id"],
                        "content": meta["content"],
                        "score": float(bm25_scores[idx]),
                        "title": meta.get("title", ""),
                        "source": meta.get("source", ""),
                        "format": meta.get("format", ""),
                        "clause_no": meta.get("clause_no", ""),
                        "page": meta.get("page"),
                        "doc_type": meta.get("doc_type", ""),
                        "grade_years": meta.get("grade_years", "all"),
                    })

        vec_items = []
        if vector_results["ids"] and vector_results["ids"][0]:
            for i, chunk_id in enumerate(vector_results["ids"][0]):
                vmeta = vector_results["metadatas"][0][i] or {}
                vec_items.append({
                    "chunk_id": chunk_id,
                    "doc_id": vmeta.get("doc_id", ""),
                    "content": vector_results["documents"][0][i],
                    "score": 1.0 - vector_results["distances"][0][i],
                    "title": vmeta.get("title", ""),
                    "source": vmeta.get("source", ""),
                    "format": vmeta.get("format", ""),
                    "clause_no": vmeta.get("clause_no", ""),
                    "page": vmeta.get("page"),
                    "doc_type": vmeta.get("doc_type", ""),
                    "grade_years": vmeta.get("grade_years", "all"),
                })

        # Python 侧过滤（年级等多值字段）
        if filters:
            vec_items = [d for d in vec_items if self._match_filters(d, filters)]
            bm25_results = [d for d in bm25_results if self._match_filters(d, filters)]

        merged = self._rrf_fusion(vec_items, bm25_results, top_k)
        return merged

    @staticmethod
    def _match_filters(meta: dict, filters: dict) -> bool:
        """判断单个 chunk 是否满足过滤条件（缺失字段视为通用，不误杀）

        年级支持两个键名：对外 API 用 `grade`，元数据字段叫 `grade_years`。
        两者都认，避免调用方按元数据名传参时静默失效（过滤不生效比过滤错误更危险）。
        """
        doc_type = filters.get("doc_type")
        if doc_type:
            allowed = doc_type if isinstance(doc_type, list) else [doc_type]
            actual = meta.get("doc_type")
            if actual and actual not in allowed:
                return False

        grade = filters.get("grade") or filters.get("grade_years")
        if grade:
            scope = (meta.get("grade_years") or "all").strip()
            if scope not in ("", "all"):
                years = [y.strip() for y in scope.split(",")]
                if grade not in years:
                    return False

        return True

    def _rrf_fusion(
        self, vec_items: list[dict], bm25_items: list[dict], top_k: int
    ) -> list[dict]:
        """Reciprocal Rank Fusion"""
        scores = {}
        items = {}
        k = 60

        for rank, item in enumerate(vec_items):
            key = item["chunk_id"]
            scores[key] = scores.get(key, 0) + 1.0 / (k + rank + 1)
            items[key] = item

        for rank, item in enumerate(bm25_items):
            key = item["chunk_id"]
            scores[key] = scores.get(key, 0) + 1.0 / (k + rank + 1)
            if key not in items:
                items[key] = item

        ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        return [{**items[key], "score": score} for key, score in ranked[:top_k]]

    @staticmethod
    def _make_item(chunk_id: str, content: str, meta: dict) -> dict:
        """把 Chroma 的 (id, 文本, metadata) 归一化成检索结果结构"""
        return {
            "chunk_id": chunk_id,
            "doc_id": meta.get("doc_id", ""),
            "chunk_idx": meta.get("chunk_idx"),
            "content": content,
            "title": meta.get("title", ""),
            "source": meta.get("source", ""),
            "format": meta.get("format", ""),
            "clause_no": meta.get("clause_no", ""),
            "page": meta.get("page"),
            "doc_type": meta.get("doc_type", ""),
            "grade_years": meta.get("grade_years", "all"),
        }

    def _rebuild_bm25(self):
        """重建 BM25 索引"""
        if not self._chunks_meta:
            self._bm25 = None
            return
        tokenized = [_tokenize(item["content"]) for item in self._chunks_meta]
        self._bm25 = BM25Okapi(tokenized)


# 全局单例
retriever = HybridRetriever()
