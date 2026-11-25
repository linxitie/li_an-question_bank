import pandas as pd

from app.models.models import PolicePost
from scripts.recruitment.import_job_excel import import_workbook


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
