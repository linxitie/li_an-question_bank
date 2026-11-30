# -*- coding: utf-8 -*-
"""内容修复中心预览：纯文本摘要与图片引用清单回归。"""
from types import SimpleNamespace

from app.services import content_gaps


def test_plain_snippet_strips_img_and_marker():
    raw = (
        '<p>题干正文</p>'
        '<img src="/static/questions/432/img_0_31ce516f.png" class="q-img" />'
        ' [IMAGE:abcd1234_1_0] '
        '&lt;img src=&quot;/static/questions/432/x.png&quot; /&gt;'
    )
    out = content_gaps._plain_snippet(raw)
    assert "题干正文" in out
    assert "<img" not in out
    assert "&lt;img" not in out
    assert "[IMAGE:" not in out
    assert "[图片]" in out


def test_image_refs_marks_existing_and_missing(monkeypatch):
    # 只验证引用归并逻辑，不依赖真实静态目录；避免 pytest 临时目录写权限问题
    monkeypatch.setattr(
        content_gaps,
        "_static_exists",
        lambda url, qid=None: str(url).endswith("/ok.png"),
    )

    q = SimpleNamespace(question_id=432)
    text = (
        '<img src="/static/questions/432/ok.png">'
        '<img src="/static/questions/432/missing.png">'
    )
    refs = content_gaps._collect_image_refs(q, [(text, "题干图")], [], {})

    by_src = {ref["src"]: ref for ref in refs}
    assert by_src["/static/questions/432/ok.png"]["exists"] is True
    assert by_src["/static/questions/432/missing.png"]["exists"] is False
    assert by_src["/static/questions/432/ok.png"]["source"] == "html"
    assert by_src["/static/questions/432/ok.png"]["label"] == "题干图"


def test_image_refs_skips_data_url():
    # 内联 base64 是已有图片，不应被当成缺图，也不应塞进列表响应。
    q = SimpleNamespace(question_id=4589)
    text = '<img src="data:image/png;base64,AAAA">'
    refs = content_gaps._collect_image_refs(q, [(text, "选项图")], [], {})
    assert refs == []


def test_scan_query_snippet_is_plain_text(monkeypatch):
    q = SimpleNamespace(
        question_id=432,
        subject_id=1,
        year=2023,
        question_content='<p>题干</p><img src="/static/questions/432/a.png">',
        quality_score=88,
    )

    class FakeQuery:
        def filter(self, *args, **kwargs):
            return self

        def all(self):
            return [q]

    class FakeDB:
        def query(self, model):
            return FakeQuery()

    monkeypatch.setattr(
        content_gaps,
        "scan_questions",
        lambda db, rows: {
            "scanned": 1,
            "gap_questions": 1,
            "by_kind": {"missing_image": 1},
            "kind_labels": content_gaps.KINDS,
            "items": [{
                "question_id": 432,
                "kinds": ["missing_image"],
                "details": {"missing_image": "1 张图解析不到文件"},
                "image_refs": [{
                    "src": "/static/questions/432/missing.png",
                    "url": "",
                    "exists": False,
                    "source": "html",
                    "label": "题干图",
                }],
            }],
        },
    )

    result = content_gaps.scan_query(FakeDB(), page=1, page_size=20)

    assert result["items"][0]["snippet"] == "题干 [图片]"
    assert result["items"][0]["image_refs"][0]["exists"] is False
