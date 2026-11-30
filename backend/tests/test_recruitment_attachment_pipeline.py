"""公告爬虫 → Excel 附件下载 → 岗位库 → 前端雷达的端到端链路测试。"""

import io
import zipfile

import pandas as pd

from app.api.v1.content import recruitment_radar as radar_module
from app.models.models import PolicePost, RecruitmentInfo
from app.services import recruitment_source_collector as collector
from app.services.recruitment_sources import RecruitmentSource


SOURCE = RecruitmentSource(
    code="test_gd",
    name="广东人事考试网",
    list_url="https://example.gov.cn/list/",
    link_regex=r"/art/\d+\.html$",
    enabled=True,
)
DETAIL_URL = "https://example.gov.cn/art/1.html"
LIST_HTML = f'<a href="{DETAIL_URL}">广东省2027年考试录用公务员公告</a>'
DETAIL_HTML = """
<html><head><title>广东省2027年考试录用公务员公告</title></head>
<body><article>
<p>全省各级机关计划招考公务员若干名，报名时间为2026年11月2日至6日。报考者须满足学历、专业、年龄及政治面貌等条件，具体岗位见附件职位表。资格审查贯穿招录全过程。</p>
<a href="/attachments/positions.xlsx">附件1：广东省2027年考试录用公务员职位表</a>
</article></body></html>
"""


def _fake_fetch(url: str, source: RecruitmentSource):
    return (LIST_HTML if url == source.list_url else DETAIL_HTML), "http"


def test_collect_source_imports_excel_attachment_into_radar(
    monkeypatch, tmp_path, db_session, client
):
    workbook = tmp_path / "positions.xlsx"
    pd.DataFrame(
        [
            {
                "招录单位": "广州市公安局某分局",
                "岗位名称": "派出所执法勤务岗位",
                "岗位代码": "GZ-001",
                "学历要求": "本科及以上",
                "专业要求": "公安学类",
                "招录人数": "2",
                "地区": "广东广州",
                "考试类型": "公安招警",
                "报名截止": "2030-12-31",
            }
        ]
    ).to_excel(workbook, index=False)

    monkeypatch.setattr(collector, "_fetch", _fake_fetch)
    monkeypatch.setattr(collector, "_download_attachment", lambda url, source: workbook)

    report = collector.collect_source(db_session, SOURCE, limit=5)

    assert report["errors"] == []
    assert report["links"] == 1
    assert report["inserted"] == 1
    assert report["excel_attachments"] == 1
    assert report["excel_jobs"] == 1

    rec = db_session.query(RecruitmentInfo).one()
    post = db_session.query(PolicePost).one()
    assert post.recruitment_id == rec.recruitment_id
    assert post.parse_status == "parsed"
    assert post.category in radar_module.RADAR_CATEGORIES

    response = client.get("/api/recruitment/radar", params={"province": "广州"})
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["job_name"] == "派出所执法勤务岗位"


def test_collect_source_dry_run_does_not_write_jobs(monkeypatch, db_session):
    monkeypatch.setattr(collector, "_fetch", _fake_fetch)

    def _should_not_download(url, source):
        raise AssertionError("dry-run 不应下载附件")

    monkeypatch.setattr(collector, "_download_attachment", _should_not_download)
    report = collector.collect_source(db_session, SOURCE, limit=5, dry_run=True)

    assert report["excel_attachments"] == 1
    assert report["inserted"] == 0
    assert db_session.query(RecruitmentInfo).count() == 0
    assert db_session.query(PolicePost).count() == 0


def test_backfill_existing_announcement_attachments(monkeypatch, tmp_path, db_session):
    workbook = tmp_path / "positions.xlsx"
    pd.DataFrame(
        [{"招录单位": "深圳市公安局", "岗位名称": "法制岗位", "地区": "广东深圳"}]
    ).to_excel(workbook, index=False)

    rec = RecruitmentInfo(
        title="广东省2027年考试录用公务员公告",
        organization="广东人事考试网",
        category="国考省考",
        url=DETAIL_URL,
        source_key=SOURCE.code,
        source_name=SOURCE.name,
        status=1,
        parse_status="published",
    )
    db_session.add(rec)
    db_session.commit()

    monkeypatch.setattr(collector, "_fetch", lambda url, source: (DETAIL_HTML, "http"))
    monkeypatch.setattr(collector, "_download_attachment", lambda url, source: workbook)

    report = collector.collect_attachments_for_existing(db_session, source_code=SOURCE.code)

    assert report["scanned"] == 1
    assert report["excel_attachments"] == 1
    assert report["excel_jobs"] == 1
    post = db_session.query(PolicePost).one()
    assert post.recruitment_id == rec.recruitment_id
    assert post.job_name == "法制岗位"


def test_infer_attachment_suffix_for_gateway_downloads():
    """下载网关 URL 无后缀：靠 MIME 或 zip 内的 xl/ 目录判定 xlsx/zip。"""

    class _Response:
        def __init__(self, content_type: str):
            self.headers = {"Content-Type": content_type}

    xlsx_mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert collector._infer_attachment_suffix(_Response(xlsx_mime), b"PK\x03\x04") == ".xlsx"

    workbook = io.BytesIO()
    with zipfile.ZipFile(workbook, "w") as archive:
        archive.writestr("xl/workbook.xml", "<workbook/>")
    assert (
        collector._infer_attachment_suffix(_Response("application/octet-stream"), workbook.getvalue())
        == ".xlsx"
    )

    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        archive.writestr("附件1：职位表.xls", "dummy")
    assert (
        collector._infer_attachment_suffix(_Response("application/octet-stream"), packed.getvalue())
        == ".zip"
    )
