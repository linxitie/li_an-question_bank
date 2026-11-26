import subprocess
import zipfile
from pathlib import Path

import pandas as pd

from app.models.models import PolicePost
from scripts.recruitment import import_job_excel
from scripts.recruitment.import_job_excel import (
    extract_excel_files,
    extract_excel_links,
    import_workbook,
)


def test_import_job_excel_maps_each_row(tmp_path, db_session):
    path = tmp_path / "test_jobs.xlsx"
    pd.DataFrame(
        [
            {
                "招录单位": "广州市公安局某分局",
                "岗位名称": "派出所执法勤务岗位",
                "岗位代码": "GZ-001",
                "学历要求": "本科及以上",
                "专业要求": "公安学类",
                "政治面貌": "中共党员",
                "招录人数": "2",
                "地区": "广东广州",
                "报名截止": "2026-12-10",
                "考试类型": "公安招警",
            },
            {
                "招录单位": "深圳市公安局某分局",
                "岗位名称": "法制支队执法岗位",
                "岗位代码": "SZ-002",
                "学历要求": "本科及以上",
                "专业要求": "法学类",
                "招录人数": "1",
                "考试类型": "省考",
            },
        ]
    ).to_excel(path, index=False)

    report = import_workbook(db_session, path, apply=True)
    rows = db_session.query(PolicePost).order_by(PolicePost.post_id).all()

    assert report["rows"] == 2
    assert report["inserted"] == 2
    assert len(rows) == 2
    assert rows[0].job_name == "派出所执法勤务岗位"
    assert rows[0].plan_count == 2
    assert rows[0].parse_status == "parsed"
    assert rows[0].status == 1
    assert rows[1].category == "省考"


def test_import_workbook_finds_header_below_title_row(tmp_path, db_session):
    path = tmp_path / "job_table.xlsx"
    pd.DataFrame(
        [
            ["2026年度省属事业单位公开招聘岗位汇总表", None, None],
            ["招聘单位", "岗位名称", "招聘人数"],
            ["某某事业单位", "综合管理岗", "3"],
        ]
    ).to_excel(path, index=False, header=False)

    report = import_workbook(db_session, path, apply=True)
    post = db_session.query(PolicePost).one()

    assert report["inserted"] == 1
    assert post.job_name == "综合管理岗"
    assert post.plan_count == 3


def test_extract_excel_links_handles_relative_zip_and_dedupes():
    html = """
    <html><body>
      <a href="/attachment/0/628/628801/4973386.zip">点击查看：附件1-5</a>
      <a href='/uploads/2026/positions.XLSX?download=1'>职位表</a>
      <a href="/uploads/2026/positions.XLSX?download=1">重复链接</a>
      <a href="javascript:void(0)">附件</a>
      <a href="/news/detail.html">公告正文</a>
    </body></html>
    """
    links = extract_excel_links(html, "https://rsks.gd.gov.cn/zwgk/content/post_1.html")

    assert links == [
        "https://rsks.gd.gov.cn/attachment/0/628/628801/4973386.zip",
        "https://rsks.gd.gov.cn/uploads/2026/positions.XLSX?download=1",
    ]


def test_extract_excel_links_detects_download_gateway_filename():
    """浙江等站点把职位表放在下载网关后，URL 无后缀但 download/锚文本有文件名。"""
    html = """
    <html><body>
      <a href="/api-gateway/jpaas-web-server/front/document/download?fileUrl=YW5Uzzlv"
         download="2027年浙江省各级机关单位公务员招考职位一览表.xlsx">职位一览表.xlsx</a>
      <a href="/news/detail.html">公告正文</a>
    </body></html>
    """
    links = extract_excel_links(html, "http://www.zjks.com/col/art/2026/a.html")

    assert links == [
        "http://www.zjks.com/api-gateway/jpaas-web-server/front/document/download?fileUrl=YW5Uzzlv"
    ]


def test_extract_excel_files_unpacks_zip(tmp_path):
    workbook = tmp_path / "职位表.xlsx"
    pd.DataFrame([{"招录单位": "某市公安局", "岗位名称": "执法勤务"}]).to_excel(
        workbook, index=False
    )
    archive = tmp_path / "attachments.zip"
    with zipfile.ZipFile(archive, "w") as packaged:
        packaged.write(workbook, arcname="附件1-职位表.xlsx")
        packaged.writestr("__MACOSX/._positions", "junk")

    files = extract_excel_files(archive)

    assert len(files) == 1
    assert files[0].name == "附件1-职位表.xlsx"
    assert files[0].read_bytes() == workbook.read_bytes()


def test_extract_excel_files_falls_back_to_bsdtar_for_rar(monkeypatch, tmp_path):
    """rarfile 无解压工具时，应回退到 bsdtar/tar.exe 并取出职位表。"""
    workbook = tmp_path / "职位表.xlsx"
    pd.DataFrame([{"招录单位": "某市公安局", "岗位名称": "执法勤务"}]).to_excel(
        workbook, index=False
    )
    archive = tmp_path / "attachments.rar"
    archive.write_bytes(b"Rar!\x1a\x07\x01\x00" + b"fake-rar-payload")

    def fake_run(cmd, **kwargs):
        if "-xf" in cmd:
            target = Path(cmd[cmd.index("-C") + 1])
            (target / "附件1-职位表.xlsx").write_bytes(workbook.read_bytes())
            return subprocess.CompletedProcess(cmd, 0, b"", b"")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(import_job_excel, "_find_rar_tar", lambda: "tar")
    monkeypatch.setattr(import_job_excel.subprocess, "run", fake_run)

    warnings: list[str] = []
    files = extract_excel_files(archive, warnings)

    assert len(files) == 1
    assert files[0].name == "附件1-职位表.xlsx"
    assert files[0].read_bytes() == workbook.read_bytes()
    assert warnings == []
