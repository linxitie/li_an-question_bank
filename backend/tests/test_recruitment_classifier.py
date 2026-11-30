"""招考分类器回归测试。"""

from app.services.recruitment_classifier import CATEGORIES, classify_recruitment, is_recruitment_title


def test_categories_cover_homepage_tabs():
    assert CATEGORIES == (
        "国考省考",
        "事业单位",
        "教师招聘",
        "国企招聘",
        "医疗卫生",
        "三支一扶",
        "公安招警",
        "基层岗位",
    )


def test_classifies_recruitment_titles():
    assert classify_recruitment("中央机关及其直属机构2027年度考试录用公务员公告") == "国考省考"
    assert classify_recruitment("2026年度省属事业单位公开招聘初级综合类岗位人员公告") == "事业单位"
    assert classify_recruitment("2026年南京市教育局公开招聘教师公告") == "教师招聘"
    assert classify_recruitment("2026年某国有企业公开招聘工作人员公告") == "国企招聘"
    assert classify_recruitment("2026年市人民医院公开招聘护士公告") == "医疗卫生"
    assert classify_recruitment("江苏省2026年高校毕业生三支一扶计划招募公告") == "三支一扶"
    assert classify_recruitment("2026年市公安局招聘警务辅助人员公告") == "公安招警"
    assert classify_recruitment("2026年街道公益性岗位招聘公告") == "基层岗位"


def test_hides_non_recruitment_news():
    assert not is_recruitment_title("习近平在庆祝中国共产党成立105周年大会上的讲话")
    assert not is_recruitment_title("中国共产党河南省第十二次代表大会隆重开幕")
    assert classify_recruitment("关于发放卫生专业技术人员职业资格证书的通知") is None
