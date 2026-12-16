import json
import math
import re
from collections import Counter
from backend.database import get_db, get_setting

VN_STOPWORDS = {
    "cho", "của", "và", "với", "các", "những", "chính", "hãng", "cao", "cấp",
    "mới", "nhất", "bản", "loại", "dùng", "giúp", "từ", "có", "không",
}


def tokenize_vn(text: str) -> list[str]:
    cleaned = re.sub(r"[^\w\s\+\-]", " ", text.lower())
    words = [w for w in cleaned.split() if len(w) > 1 and w not in VN_STOPWORDS]
    bigrams = [f"{words[i]}_{words[i+1]}" for i in range(len(words) - 1)]
    return words + bigrams


def cosine_sparse(vec_a: dict[str, float], vec_b: dict[str, float]) -> float:
    if not vec_a or not vec_b:
        return 0.0
    common = set(vec_a.keys()) & set(vec_b.keys())
    dot = sum(vec_a[k] * vec_b[k] for k in common)
    norm_a = math.sqrt(sum(v * v for v in vec_a.values()))
    norm_b = math.sqrt(sum(v * v for v in vec_b.values()))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def cosine_dense(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def refresh_gemini_embeddings() -> int:
    """Optional: Generates dense embeddings using gemini-embedding-001 when gemini_api_key is configured."""
    api_key = get_setting("gemini_api_key", "").strip()
    if not api_key:
        raise ValueError("Chưa cấu hình Gemini API Key trong mục Cấu hình API.")

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)

    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT p.item_id, p.name, p.tags, p.price, c.name AS category_name
            FROM products p
            JOIN categories c ON c.id = p.category_id
            ORDER BY p.item_id
            """
        ).fetchall()

    if not rows:
        return 0

    texts = [
        f"Ngành hàng: {r['category_name']}. Sản phẩm: {r['name']}. Đặc tính: {r['tags']}. Giá: {r['price']} VND"
        for r in rows
    ]

    response = client.models.embed_content(
        model="gemini-embedding-001",
        contents=texts,
        config=types.EmbedContentConfig(output_dimensionality=256),
    )

    embeddings = getattr(response, "embeddings", None) or []
    updated = 0
    with get_db() as conn:
        for row, emb in zip(rows, embeddings):
            values = list(getattr(emb, "values", []) or [])
            if values:
                conn.execute(
                    "UPDATE products SET embedding_json = ? WHERE item_id = ?",
                    (json.dumps(values), row["item_id"]),
                )
                updated += 1
    return updated


def get_similar_products(target_item_id: int, limit: int = 6) -> list[dict]:
    """
    Finds top competing/similar Shopee products using hybrid vector similarity:
    - Dense Gemini vector similarity (if available) + Vietnamese bigram TF-IDF cosine similarity
    - Category affinity & logarithmic price-band proximity
    """
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT p.*, c.name AS category_name, s.name AS shop_name, s.is_mall,
                   (SELECT COUNT(DISTINCT kp.kol_id) FROM kol_promotions kp WHERE kp.item_id = p.item_id) AS kol_count
            FROM products p
            JOIN categories c ON c.id = p.category_id
            JOIN shops s ON s.shop_id = p.shop_id
            """
        ).fetchall()

    products = [dict(r) for r in rows]
    target = next((p for p in products if p["item_id"] == target_item_id), None)
    if not target:
        return []

    # Build TF-IDF vectors across corpus
    doc_tokens = {}
    df = Counter()
    total_docs = len(products)
    for p in products:
        text = f"{p['name']} {p['tags'].replace(',', ' ')} {p['category_name']}"
        toks = tokenize_vn(text)
        doc_tokens[p["item_id"]] = toks
        for unique_t in set(toks):
            df[unique_t] += 1

    tfidf_vecs = {}
    for item_id, toks in doc_tokens.items():
        tf = Counter(toks)
        vec = {}
        for term, freq in tf.items():
            idf = math.log((total_docs + 1) / (df[term] + 1)) + 1.0
            vec[term] = (1.0 + math.log(freq)) * idf
        tfidf_vecs[item_id] = vec

    target_dense = json.loads(target["embedding_json"]) if target.get("embedding_json") else None
    target_tags = {t.strip().lower() for t in (target.get("tags") or "").split(",") if t.strip()}
    target_price = max(1000, int(target["price"]))

    scored = []
    for cand in products:
        if cand["item_id"] == target_item_id:
            continue

        lexical_sim = cosine_sparse(tfidf_vecs[target_item_id], tfidf_vecs[cand["item_id"]])

        cand_dense = json.loads(cand["embedding_json"]) if cand.get("embedding_json") else None
        if target_dense and cand_dense:
            semantic_sim = 0.55 * cosine_dense(target_dense, cand_dense) + 0.45 * lexical_sim
            engine_mode = "Gemini AI Vector + TF-IDF"
        else:
            semantic_sim = lexical_sim
            engine_mode = "Semantic TF-IDF + Phân khúc"

        same_cat = 1.0 if cand["category_id"] == target["category_id"] else 0.0
        cand_price = max(1000, int(cand["price"]))
        log_price_diff = abs(math.log(target_price) - math.log(cand_price))
        price_sim = math.exp(-1.25 * log_price_diff)  # 1.0 when identical price, smooth decay

        cand_tags = {t.strip().lower() for t in (cand.get("tags") or "").split(",") if t.strip()}
        shared_tags = sorted(target_tags & cand_tags)
        tag_jaccard = (len(shared_tags) / len(target_tags | cand_tags)) if (target_tags and cand_tags) else 0.0

        # Weighted composite similarity score
        final_score = (
            0.48 * semantic_sim
            + 0.24 * same_cat
            + 0.16 * tag_jaccard
            + 0.12 * price_sim
        )

        # Require meaningful relevance
        if final_score < 0.22:
            continue

        reasons = []
        if same_cat > 0:
            reasons.append(f"Cùng ngành {cand['category_name']}")
        if shared_tags:
            reasons.append("Trùng đặc tính: " + ", ".join(shared_tags[:3]))
        price_diff_pct = round(((cand_price - target_price) / target_price) * 100.0, 1)
        if abs(price_diff_pct) <= 20:
            reasons.append("Cùng phân khúc giá")
        elif price_diff_pct < 0:
            reasons.append(f"Giá mềm hơn {abs(price_diff_pct)}%")
        else:
            reasons.append(f"Phân khúc cao hơn +{price_diff_pct}%")

        scored.append(
            {
                "item_id": cand["item_id"],
                "shop_id": cand["shop_id"],
                "shop_name": cand["shop_name"],
                "is_mall": bool(cand["is_mall"]),
                "category_id": cand["category_id"],
                "category_name": cand["category_name"],
                "name": cand["name"],
                "price": cand["price"],
                "price_diff_pct": price_diff_pct,
                "commission_rate": cand["commission_rate"],
                "sold_30d": cand["sold_30d"],
                "revenue_30d": cand["revenue_30d"],
                "growth_rate_7d": cand["growth_rate_7d"],
                "rating": cand["rating"],
                "kol_count": cand["kol_count"],
                "product_url": cand["product_url"],
                "affiliate_url": cand["affiliate_url"],
                "similarity_pct": min(99.0, round(final_score * 115.0, 1)),
                "match_reasons": reasons,
                "engine_mode": engine_mode,
            }
        )

    scored.sort(key=lambda x: x["similarity_pct"], reverse=True)
    return scored[:limit]
