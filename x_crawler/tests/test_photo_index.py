"""사진 인덱서의 계획(무엇을 새로 만들고 지울지) — DB·모델 없이."""

from x_crawler.photo_index import plan, vector_id

MODEL = "m1"


def post(pid: str, *urls: str) -> dict:
    return {"_id": pid, "account": "we_nmixx", "posted_at": "2026-12-01", "photo_links": list(urls)}


def test_new_photos_are_planned():
    p = plan([post("a", "https://cdn/1.jpg", "https://cdn/2.jpg")], {}, MODEL)
    assert [t["_id"] for t in p["todo"]] == ["a:0", "a:1"]
    assert p["stale"] == [] and p["skipped"] == []


def test_already_indexed_photos_are_skipped():
    existing = {vector_id("a", 0): ("https://cdn/1.jpg", MODEL)}
    p = plan([post("a", "https://cdn/1.jpg")], existing, MODEL)
    assert p["todo"] == []


def test_changed_url_or_model_is_redone():
    existing = {"a:0": ("https://cdn/old.jpg", MODEL), "a:1": ("https://cdn/2.jpg", "old-model")}
    p = plan([post("a", "https://cdn/1.jpg", "https://cdn/2.jpg")], existing, MODEL)
    assert [t["_id"] for t in p["todo"]] == ["a:0", "a:1"]


def test_vectors_of_removed_posts_or_photos_are_stale():
    existing = {"gone:0": ("u", MODEL), "a:0": ("https://cdn/1.jpg", MODEL), "a:1": ("u2", MODEL)}
    p = plan([post("a", "https://cdn/1.jpg")], existing, MODEL)
    assert p["stale"] == ["a:1", "gone:0"]


def test_broken_urls_are_skipped_not_indexed():
    p = plan([post("a", "None/mixxtopia-media/x.jpg", "https://cdn/2.jpg")], {}, MODEL)
    assert [t["_id"] for t in p["todo"]] == ["a:1"]
    assert p["skipped"] == [("a:0", "None/mixxtopia-media/x.jpg")]
    # 깨진 주소의 기존 벡터는 지운다(주소가 고쳐지면 다시 만든다)
    p2 = plan(
        [post("a", "None/mixxtopia-media/x.jpg")], {"a:0": ("https://cdn/x.jpg", MODEL)}, MODEL
    )
    assert p2["stale"] == ["a:0"]
