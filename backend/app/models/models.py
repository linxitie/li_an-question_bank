"""
数据库模型定义
"""
from datetime import datetime
from typing import Optional
from sqlalchemy import (
    Column, Integer, SmallInteger, Float, Boolean, String, Text, DateTime, Date, DECIMAL,
    Enum, JSON, ForeignKey, Index, UniqueConstraint, BigInteger
)
from sqlalchemy.orm import relationship
from ..core.database import Base

# ------------------------------
# 用户模型
# ------------------------------

class SysUser(Base):
    """系统用户表"""
    __tablename__ = "sys_user"
    
    user_id = Column(Integer, primary_key=True, autoincrement=True, comment="用户ID")
    user_no = Column(String(50), nullable=False, unique=True, comment="用户编号")
    username = Column(String(100), nullable=False, comment="用户名")
    password = Column(String(255), nullable=False, comment="密码")
    email = Column(String(100), comment="邮箱")
    phone = Column(String(20), nullable=False, comment="手机号")
    avatar = Column(String(500), comment="头像URL")
    avatar_frame = Column(String(50), comment="头像框标识(金币购商城兑换)")
    nickname = Column(String(50), comment="论坛昵称(为空时回退username)")
    signature = Column(String(200), comment="个性签名")
    gender = Column(Enum("男", "女", "未知"), default="未知", comment="性别")
    user_type = Column(Enum("student", "teacher", "admin"), nullable=False, comment="用户类型")
    department = Column(String(100), comment="学院/部门")
    class_name = Column(String(100), comment="班级")
    school = Column(String(100), default="中国人民警察大学", comment="学校")
    nianji = Column(String(50), comment="年级")
    id_card = Column(String(20), comment="身份证号")
    title = Column(String(50), comment="职称")
    specialty = Column(String(100), comment="专业领域")
    role_level = Column(Integer, default=1, comment="权限级别")
    status = Column(Integer, default=1, comment="状态")
    total_coins = Column(Integer, default=0, comment="金币总数")
    continuous_checkin_days = Column(Integer, default=0, comment="连续签到天数")
    total_checkin_days = Column(Integer, default=0, comment="累计签到天数")
    register_time = Column(DateTime, default=datetime.now, comment="注册时间")
    last_login = Column(DateTime, comment="最后登录时间")

    # === 三端分离架构新增字段 ===
    is_disabled = Column(Integer, default=0, comment="是否禁用 0正常/1禁用")
    disabled_reason = Column(String(255), comment="禁用原因")
    last_login_ip = Column(String(45), comment="最后登录IP地址")
    password_reset_token = Column(String(255), comment="密码重置令牌(哈希)")
    password_reset_expire = Column(DateTime, comment="密码重置令牌过期时间")
    created_by = Column(BigInteger, ForeignKey("sys_user.user_id"), comment="创建人ID(管理员创建教师)")
    school_id = Column(Integer, comment="所属学校/机构ID")
    device_sessions = Column(JSON, default=list, comment="设备会话列表")

    # === 管理员端用户合并模块新增字段 ===
    is_deleted = Column(Integer, default=0, comment="删除状态 0正常/1回收站/2已注销")
    deleted_at = Column(DateTime, comment="删除时间")
    deleted_by = Column(BigInteger, ForeignKey("sys_user.user_id"), comment="删除操作人")
    delete_reason = Column(String(255), comment="删除原因")

    # === 学生端「我的」模块新增字段 ===
    growth_points = Column(Integer, default=0, comment="累计成长值(学习等级)")
    settings = Column(JSON, comment="通知/隐私偏好JSON")
    accuracy80_streak = Column(Integer, default=0, comment="连续练习正确率≥80%次数")
    perfect_streak = Column(Integer, default=0, comment="连续练习全部答对次数")

    # === 徽章生成器新增计数字段 ===
    ai_qa_total = Column(Integer, default=0, comment="AI问答累计次数")
    news_read_total = Column(Integer, default=0, comment="时政资讯阅读累计次数")
    news_read_today = Column(Integer, default=0, comment="时政资讯当日阅读次数")
    news_read_date = Column(Date, comment="时政资讯当日计数对应日期")
    recruit_read_total = Column(Integer, default=0, comment="招考信息浏览累计次数")
    recruit_read_today = Column(Integer, default=0, comment="招考信息当日浏览次数")
    recruit_read_date = Column(Date, comment="招考信息当日计数对应日期")
    ai_qa_count = Column(Integer, default=0, comment="AI问答累计次数")
    news_read_count = Column(Integer, default=0, comment="时政资讯阅读累计次数")
    recruit_read_count = Column(Integer, default=0, comment="招考信息浏览累计次数")

    # 自引用关系：创建人
    creator = relationship("SysUser", remote_side=[user_id], foreign_keys=[created_by])

    __table_args__ = (
        Index("idx_user_no", user_no),
        Index("idx_user_type", user_type),
        Index("idx_status_sysuser", status),
        Index("idx_is_disabled", is_disabled),
        Index("idx_department", department, class_name),
        Index("idx_school_id", school_id),
        Index("idx_is_deleted", is_deleted),
    )

class SysLoginLog(Base):
    """用户登录日志表"""
    __tablename__ = "sys_login_log"
    
    log_id = Column(Integer, primary_key=True, autoincrement=True, comment="日志ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    login_time = Column(DateTime, default=datetime.now, comment="登录时间")
    login_ip = Column(String(50), comment="登录IP")
    login_device = Column(String(200), comment="登录设备")
    login_status = Column(Integer, default=1, comment="登录状态")
    failure_reason = Column(String(200), comment="失败原因")
    
    user = relationship("SysUser")
    
    __table_args__ = (
        Index("idx_user_id_sysloginlog", user_id),
        Index("idx_login_time", login_time),
    )

# ------------------------------
# 题库模型
# ------------------------------

class QuestionSubject(Base):
    """科目分类表"""
    __tablename__ = "question_subject"
    
    subject_id = Column(Integer, primary_key=True, autoincrement=True, comment="科目ID")
    subject_name = Column(String(50), nullable=False, comment="科目名称")
    subject_code = Column(String(20), unique=True, comment="科目代码")
    description = Column(String(500), comment="科目描述")
    sort_order = Column(Integer, default=1, comment="排序")
    status = Column(Integer, default=1, comment="状态")
    
    __table_args__ = (
        Index("idx_subject_code", subject_code),
    )

class QuestionType(Base):
    """题型表"""
    __tablename__ = "question_type"
    
    type_id = Column(Integer, primary_key=True, autoincrement=True, comment="题型ID")
    type_name = Column(String(50), nullable=False, comment="题型名称")
    type_code = Column(String(20), unique=True, comment="题型代码")
    subject_id = Column(Integer, ForeignKey("question_subject.subject_id"), comment="关联科目ID")
    description = Column(String(500), comment="题型描述")
    is_objective = Column(Integer, default=1, comment="是否客观题")
    sort_order = Column(Integer, default=1, comment="排序")
    
    subject = relationship("QuestionSubject")
    
    __table_args__ = (
        Index("idx_type_code", type_code),
        Index("idx_type_subject_id", subject_id),
    )

class KnowledgePoint(Base):
    """知识点/考点表 — 支持三级分类（科目→子科目→考点）"""
    __tablename__ = "knowledge_point"

    point_id = Column(Integer, primary_key=True, autoincrement=True, comment="知识点ID")
    point_name = Column(String(200), nullable=False, comment="知识点名称")
    subject_id = Column(Integer, ForeignKey("question_subject.subject_id"), nullable=False, comment="所属科目")
    sub_category_id = Column(Integer, ForeignKey("sub_categories.id"), nullable=True, comment="所属子科目ID（三级分类）")
    parent_id = Column(BigInteger, ForeignKey("knowledge_point.point_id"), default=0, comment="父知识点ID（旧树形结构）")
    level = Column(Integer, default=1, comment="层级")
    description = Column(String(500), comment="知识点描述")
    sort_order = Column(Integer, default=1, comment="排序")
    status = Column(Integer, default=1, comment="状态：1正常/0隐藏")

    subject = relationship("QuestionSubject")
    sub_category = relationship("SubCategory", foreign_keys=[sub_category_id])
    parent = relationship("KnowledgePoint", remote_side=[point_id])

    __table_args__ = (
        Index("idx_subject_point", subject_id, point_name),
        Index("idx_parent_id", parent_id),
        Index("idx_kp_sub_category", sub_category_id),
    )

class QuestionBank(Base):
    """题库主表"""
    __tablename__ = "question_bank"
    
    question_id = Column(Integer, primary_key=True, autoincrement=True, comment="题目ID")
    subject_id = Column(Integer, ForeignKey("question_subject.subject_id"), nullable=False, comment="科目ID")
    type_id = Column(Integer, ForeignKey("question_type.type_id"), nullable=False, comment="题型ID")
    question_content = Column(Text, nullable=False, comment="题目内容")
    options = Column(JSON, comment="选项")
    answer = Column(Text, nullable=False, comment="正确答案")
    answer_analysis = Column(Text, comment="答案解析")
    point_id = Column(BigInteger, ForeignKey("knowledge_point.point_id"), comment="知识点ID")
    sub_category_id = Column(Integer, ForeignKey("sub_categories.id"), nullable=True, comment="归一化子科目ID（NULL=未分类）")
    difficulty = Column(Integer, default=3, comment="难度")
    score = Column(DECIMAL(5, 2), default=0.00, comment="题目分值")
    year = Column(Integer, comment="考试年份")
    source = Column(String(200), comment="题目来源")
    tags = Column(String(500), comment="标签")
    video_url = Column(String(500), comment="讲解视频URL")
    accuracy_rate = Column(DECIMAL(5, 2), default=0.00, comment="正确率")
    exam_frequency = Column(Integer, default=0, comment="考试频率")
    
    # 子科目分类（行测/申论/公专）
    # 注：科学推理 为实测补充（4 套卷以「科学推理」替代「数量关系」：广东/河南等）。
    # 实测 SQLite 侧为 VARCHAR(7) 且无 CHECK 约束（SQLAlchemy 2.0 Enum.create_constraint
    # 默认 False），故补该值**无需 DB 结构迁移**。
    xingce_subcategory = Column(Enum(
        "政治理论", "常识判断", "言语理解与表达", "数量关系",
        "判断推理", "资料分析", "知觉速度与准确性", "科学推理",
        "常识", "速度与知觉训练", "语言理解与表达", "无"  # 旧值兼容
    ), default="无", comment="行测细分类型")
    shenlun_subcategory = Column(Enum(
        "归纳概括", "综合分析", "提出对策", "应用文写作", "议论文写作", "无"
    ), default="无", comment="申论细分类型")
    gongzhuan_subcategory = Column(Enum(
        "职业素养", "基础知识", "基本警务能力",
        "法律知识", "业务能力", "无"  # 旧值兼容
    ), default="无", comment="公专细分类型")
    
    creator_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="创建人ID")
    auditor_id = Column(BigInteger, ForeignKey("sys_user.user_id"), comment="审核人ID")
    audit_status = Column(Integer, default=0, comment="审核状态")
    audit_comment = Column(String(500), comment="审核意见")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")
    status = Column(Integer, default=1, comment="状态")
    version = Column(Integer, default=1, comment="版本号")

    # ===== 复合题（题组）扩展字段（v1.1 §3.1 表2；group_id=0 表示非复合题）=====
    group_id = Column(Integer, default=0, comment="所属题组ID（question_groups.id，0=非复合题）")
    parent_id = Column(Integer, default=0, comment="母题ID（0=无母题）")
    question_level = Column(Integer, default=1, comment="题目层级：1=母题/独立题 2=小题")
    sort_order = Column(Integer, default=0, comment="题组内排序")
    question_number = Column(String(10), comment="原题号（如71、72）")
    # P1/P3b：题型判定置信度不足时置 1，交由教师在「题目管理 → 待复核」筛选中人工确认。
    # 0=已确认/无需复核，1=待复核。写入时机：导入管线判定 confidence < 阈值时。
    # 待人工复核标记。**语义已由任务 13 扩展**，原注释仅写「题型存疑」，
    # 与实际用途不符会误导后续维护者。四类触发情形（任一命中即置 1）：
    #   1. 选项待补文字 —— 选项 A/B/C/D 键存在但值全空（纯图片选项）
    #   2. 答案缺失
    #   3. 解析缺失
    #   4. 材料关联异常 —— 资料分析题未关联到材料块
    # 另保留原语义：题型存疑（解析器判定 suspicious）。
    # 注意与 question_import 的 `blocked` 是两套语义：`blocked` 阻断确认入库，
    # `need_review` 只标红提示且**仍然入库**（用户决策：不达标也入库，不静默丢弃）。
    need_review = Column(Integer, default=0, comment="待人工复核标记：1=题型存疑/选项待补文字/答案缺失/解析缺失/材料关联异常 0=正常")
    # 复核原因与状态（v1.1 T1）：只新增可空列，存量库由 schema_heal 启动自愈补列。
    # review_reasons 存 JSON 数组（code/label/level/field/hint），不再只存中文自由文本。
    review_reasons = Column(Text, comment="复核原因 JSON 数组（review_rules.REASONS 的 code）")
    review_level = Column(String(8), comment="复核最高级别：blocker/warn/none")
    review_status = Column(String(16), default="none", comment="复核状态：pending/confirmed/misjudged/recomputed/none")
    reviewed_at = Column(DateTime, comment="最近一次人工确认/误判时间")
    reviewed_by = Column(BigInteger, comment="最近一次人工确认/误判操作人")
    review_note = Column(Text, comment="人工确认/误判备注（可选）")
    # 申论题目要求（乙方案）：采集/作答/格式要求原文，可能是纯文本也可能是「（1）（2）」分点。
    # 独立成列而非塞进 question_content：要求是采分点依据，题库要能单独检索与比对。
    # 缺解析时留空，绝不伪造。
    requirements = Column(Text, comment="申论题目要求（作答要求/采分点依据）")

    subject = relationship("QuestionSubject")
    type = relationship("QuestionType")
    point = relationship("KnowledgePoint")
    sub_category = relationship("SubCategory")
    creator = relationship("SysUser", foreign_keys=[creator_id])
    auditor = relationship("SysUser", foreign_keys=[auditor_id])

    __table_args__ = (
        Index("idx_subject", subject_id),
        Index("idx_type", type_id),
        Index("idx_point", point_id),
        Index("idx_question_sub_category", sub_category_id),
        Index("idx_difficulty", difficulty),
        Index("idx_audit_status", audit_status),
        Index("idx_creator_questionbank", creator_id),
        Index("idx_questions_subject_status", "subject_id", "status"),
        Index("idx_questions_creator_status", "creator_id", "status"),
        Index("idx_group_id", group_id),
    )


class QuestionGroup(Base):
    """题组表（复合题：共享材料/情境 → 小题集合）。

    设计原则（方案 v1.1 §7.5 适配层）：题组仅是"展示聚合视图"，不是新业务实体——
    组卷/答题/计分/统计仍以 question_bank 扁平小题为操作单元。
    SQLite 兼容：JSON 类字段用 TEXT 存储 JSON 串；自增用 Integer PK。
    """
    __tablename__ = "question_groups"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="题组ID")
    group_type = Column(String(20), default="material",
                        comment="题组类型：material/scenario/passage/data_analysis")
    shared_content = Column(Text, comment="共享内容（材料/情境/文章）")
    shared_content_images = Column(Text, comment="共享内容图片URL列表（JSON串）")
    title = Column(String(200), comment="题组标题（如：根据以下情境材料，回答71-73题）")
    subject = Column(String(20), comment="科目：行测/申论/公专")
    difficulty = Column(String(10), comment="整体难度")
    source = Column(String(50), comment="来源（试卷名/年份）")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")

    __table_args__ = (
        Index("idx_qgroup_subject", subject),
    )

class QuestionEditLog(Base):
    """题库编辑日志表"""
    __tablename__ = "question_edit_log"
    
    log_id = Column(Integer, primary_key=True, autoincrement=True, comment="日志ID")
    question_id = Column(BigInteger, ForeignKey("question_bank.question_id"), nullable=False, comment="题目ID")
    editor_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="编辑人ID")
    action_type = Column(Enum("CREATE", "UPDATE", "DELETE", "AUDIT"), comment="操作类型")
    old_data = Column(JSON, comment="修改前数据")
    new_data = Column(JSON, comment="修改后数据")
    edit_time = Column(DateTime, default=datetime.now, comment="操作时间")
    remark = Column(String(500), comment="备注")
    
    question = relationship("QuestionBank")
    editor = relationship("SysUser")
    
    __table_args__ = (
        Index("idx_question_id_questioneditlog", question_id),
        Index("idx_editor_id", editor_id),
        Index("idx_edit_time", edit_time),
    )

# ------------------------------
# 试卷模型
# ------------------------------

class ExamPaper(Base):
    """试卷主表"""
    __tablename__ = "exam_paper"
    
    paper_id = Column(Integer, primary_key=True, autoincrement=True, comment="试卷ID")
    paper_name = Column(String(200), nullable=False, comment="试卷名称")
    original_title = Column(Text, comment="原始文档标题")
    paper_code = Column(String(50), unique=True, nullable=False, comment="试卷编号")
    subject_id = Column(Integer, ForeignKey("question_subject.subject_id"), nullable=False, comment="科目ID")
    subject_confidence = Column(DECIMAL(3, 2), comment="科目识别置信度")
    is_manually_confirmed = Column(Integer, default=0, comment="是否人工确认 0否/1是")
    detected_subject = Column(String(50), comment="系统识别的科目")
    composition_method = Column(Enum("AUTO", "MANUAL", "TEMPLATE", "SMART", "IMPORT"), nullable=False, comment="组卷方式")
    creator_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="出卷人ID")
    approver_id = Column(BigInteger, ForeignKey("sys_user.user_id"), comment="审批人ID")
    duration = Column(Integer, nullable=False, comment="考试时长")
    total_score = Column(DECIMAL(10, 2), nullable=False, comment="试卷总分")
    difficulty = Column(Integer, default=3, comment="难度")
    question_count = Column(Integer, default=0, comment="题目数量")
    exam_type = Column(Enum("SIMULATION", "PRACTICE", "FORMAL"), default="SIMULATION", comment="考试类型")
    paper_type = Column(Enum("DRAFT", "PENDING", "APPROVED", "PUBLISHED", "ENDED"), default="DRAFT", comment="试卷状态")
    publish_target = Column(String(20), comment="发布目标: past_paper(历年试卷)/mock_exam(小模考)")
    # P2（2026-11-09）：考试开关注（与"资料上架"独立）。
    # 为什么单独三列而不是复用 paper_type：paper_type 表达"这份卷是否已发布"，
    # 而"现在这一刻允许不允许学生进"是运营动作（定时开放、临时关闭），两者混用会导致
    # "关考试"必须把资料一起下架。判定采用**读取时按时间窗计算**，不依赖定时任务：
    #   可进入 = PUBLISHED 且 exam_open=1 且 now∈[open_at, close_at) 且 question_count>0
    exam_open = Column(Integer, default=1, nullable=True,
                       comment="考试总闸: 1开/0关（NULL 视为开，兼容老数据）")
    exam_open_at = Column(DateTime, nullable=True, comment="定时开放开始时间（空=不限）")
    exam_close_at = Column(DateTime, nullable=True, comment="定时关闭时间（空=不限）")
    exam_time = Column(DateTime, comment="考试时间")
    start_time = Column(DateTime, comment="开始时间")
    end_time = Column(DateTime, comment="结束时间")
    description = Column(Text, comment="试卷描述")
    knowledge_range = Column(String(1000), comment="知识点范围")
    question_ratio = Column(JSON, comment="题型比例")
    shuffle_questions = Column(Integer, default=0, comment="是否打乱题目顺序")
    shuffle_options = Column(Integer, default=1, comment="是否打乱选项顺序")
    anti_cheating = Column(Integer, default=0, comment="是否防作弊")
    show_result_quickly = Column(Integer, default=0, comment="是否立即显示结果")
    show_answer_quickly = Column(Integer, default=0, comment="是否立即显示答案")
    max_attempts = Column(Integer, default=1, comment="最大答题次数")
    allow_late_submit = Column(Integer, default=1, comment="是否允许迟交")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")
    publish_time = Column(DateTime, comment="发布时间")
    
    subject = relationship("QuestionSubject")
    creator = relationship("SysUser", foreign_keys=[creator_id])
    approver = relationship("SysUser", foreign_keys=[approver_id])
    
    __table_args__ = (
        Index("idx_paper_code", paper_code),
        Index("idx_subject_id", subject_id),
        Index("idx_creator_exampaper", creator_id),
        Index("idx_paper_type", paper_type),
        Index("idx_exam_time", exam_time),
        Index("idx_papers_subject_status", "subject_id", "paper_type"),
        Index("idx_papers_creator_status", "creator_id", "paper_type"),
    )

class PaperQuestionRelation(Base):
    """试卷题目关联表"""
    __tablename__ = "paper_question_relation"
    
    relation_id = Column(Integer, primary_key=True, autoincrement=True, comment="关联ID")
    paper_id = Column(BigInteger, ForeignKey("exam_paper.paper_id"), nullable=False, comment="试卷ID")
    question_id = Column(BigInteger, ForeignKey("question_bank.question_id"), nullable=False, comment="题目ID")
    question_order = Column(Integer, nullable=False, comment="题目顺序")
    question_score = Column(DECIMAL(5, 2), nullable=False, comment="本题分数")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    
    paper = relationship("ExamPaper")
    question = relationship("QuestionBank")
    
    __table_args__ = (
        UniqueConstraint("paper_id", "question_id", name="uk_paper_question"),
        Index("idx_paper_id_paperquestionrelation", paper_id),
        Index("idx_question_id_paperquestionrelation", question_id),
    )

class PaperApproval(Base):
    """试卷审批记录表"""
    __tablename__ = "paper_approval"
    
    approval_id = Column(Integer, primary_key=True, autoincrement=True, comment="审批记录ID")
    paper_id = Column(BigInteger, ForeignKey("exam_paper.paper_id"), nullable=False, comment="试卷ID")
    approver_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="审批人ID")
    approval_result = Column(Enum("PENDING", "APPROVED", "REJECTED"), default="PENDING", comment="审批结果")
    approval_opinion = Column(Text, comment="审批意见")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    approval_time = Column(DateTime, comment="审批时间")
    
    paper = relationship("ExamPaper")
    approver = relationship("SysUser")
    
    __table_args__ = (
        Index("idx_paper_id_paperapproval", paper_id),
        Index("idx_approver_id", approver_id),
    )

# ------------------------------
# 考试执行模型
# ------------------------------

class ExamRecord(Base):
    """考试记录表"""
    __tablename__ = "exam_record"
    
    record_id = Column(Integer, primary_key=True, autoincrement=True, comment="考试记录ID")
    paper_id = Column(BigInteger, ForeignKey("exam_paper.paper_id"), nullable=False, comment="试卷ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="考生ID")
    exam_type = Column(Enum("SELF_TEST", "MOCK_EXAM"), nullable=False, comment="考试类型: SELF_TEST自测/MOCK_EXAM模考")
    start_time = Column(DateTime, nullable=False, comment="开始时间")
    end_time = Column(DateTime, comment="结束时间")
    duration_used = Column(Integer, comment="用时")
    total_score = Column(DECIMAL(10, 2), default=0.00, comment="总分")
    is_completed = Column(Integer, default=0, comment="是否完成")
    # 口径 A（2026-11-09 统一，见 docs/plans/考试评分口径_is_scored统一_方案_v1.md）：
    # `is_scored=1` 表示**分数已完全确定**（已交卷 且 不存在待人工评分的明细），
    # 不再表示"提交过"；写入统一走 `services/exam_scoring.finalize_record()`。
    is_scored = Column(Integer, default=0, comment="分数是否已完全确定(1=无待人工评分项)")
    # 三个派生字段：只增不改，供结果页/成绩单/学情使用（旧字段语义不动）
    manual_pending_count = Column(Integer, default=0, comment="待人工评分题数(is_correct为NULL)")
    answered_count = Column(Integer, default=0, comment="已作答题数(答案非空)")
    question_total = Column(Integer, default=0, comment="本卷题数(分母)")
    submit_time = Column(DateTime, comment="提交时间")
    is_late = Column(Integer, default=0, comment="是否迟交")
    attempt_count = Column(Integer, default=1, comment="答题次数")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    
    paper = relationship("ExamPaper")
    user = relationship("SysUser")
    
    __table_args__ = (
        # B4修复: 移除uk_paper_user唯一约束，允许多次参加同一试卷
        Index("idx_paper_id_examrecord", paper_id),
        Index("idx_user_id_examrecord", user_id),
        Index("idx_paper_user_examrecord", paper_id, user_id),
        Index("idx_start_time", start_time),
        Index("idx_is_completed_examrecord", is_completed),
    )

class ExamAnswerDetail(Base):
    """答题详情表"""
    __tablename__ = "exam_answer_detail"
    
    detail_id = Column(Integer, primary_key=True, autoincrement=True, comment="答题详情ID")
    record_id = Column(BigInteger, ForeignKey("exam_record.record_id"), nullable=False, comment="考试记录ID")
    question_id = Column(BigInteger, ForeignKey("question_bank.question_id"), nullable=False, comment="题目ID")
    student_answer = Column(Text, comment="学生答案")
    is_correct = Column(Integer, comment="是否正确")
    time_spent = Column(Integer, comment="答题耗时")
    score_obtained = Column(DECIMAL(5, 2), default=0.00, comment="获得分数")
    difficulty = Column(Integer, comment="题目难度")
    correct_answer = Column(Text, comment="正确答案")
    answer_analysis = Column(Text, comment="答案解析")
    knowledge_point = Column(String(200), comment="知识点")
    note = Column(Text, comment="学生笔记")
    frequency = Column(Integer, default=0, comment="出题频率")
    correct_rate = Column(DECIMAL(10, 2), comment="正确率")
    create_time = Column(DateTime, default=datetime.now, comment="答题时间")
    
    record = relationship("ExamRecord")
    question = relationship("QuestionBank")
    
    __table_args__ = (
        Index("idx_record_id_examanswerdetail", record_id),
        Index("idx_question_id_examanswerdetail", question_id),
        Index("idx_is_correct", is_correct),
    )

class ScoreAnalysis(Base):
    """成绩分析表"""
    __tablename__ = "score_analysis"
    
    analysis_id = Column(Integer, primary_key=True, autoincrement=True, comment="分析ID")
    record_id = Column(BigInteger, ForeignKey("exam_record.record_id"), nullable=False, comment="考试记录ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), comment="学生ID")
    teacher_id = Column(BigInteger, ForeignKey("sys_user.user_id"), comment="指导教师ID")
    exam_type = Column(String(50), comment="考试类型")
    total_score = Column(DECIMAL(10, 2), nullable=False, comment="总分")
    score_percentage = Column(DECIMAL(5, 2), comment="得分率")
    subject_scores = Column(JSON, comment="各科目得分")
    question_type_scores = Column(JSON, comment="各题型得分")
    knowledge_scores = Column(JSON, comment="各知识点得分")
    shenlun_score = Column(DECIMAL(10,2), default=0.00, comment="申论得分")
    xingce_score = Column(DECIMAL(10,2), default=0.00, comment="行测得得分")
    police_score = Column(DECIMAL(10,2), default=0.00, comment="公专得分")
    single_correct_count = Column(Integer, default=0, comment="单选题正确数")
    multiple_correct_count = Column(Integer, default=0, comment="多选题正确数")
    essay_score = Column(DECIMAL(10,2), default=0.00, comment="论述题得分")
    practical_score = Column(DECIMAL(10,2), default=0.00, comment="应用文写作得分")
    argument_score = Column(DECIMAL(10,2), default=0.00, comment="议论文写作得分")
    analysis_chart_data = Column(JSON, comment="分析图数据")
    weak_points = Column(JSON, comment="薄弱知识点")
    improvement_suggestion = Column(Text, comment="提升建议")
    analysis_time = Column(DateTime, default=datetime.now, comment="分析时间")
    
    student = relationship("SysUser", foreign_keys=[user_id])
    teacher = relationship("SysUser", foreign_keys=[teacher_id])
    record = relationship("ExamRecord")
    
    __table_args__ = (
        Index("idx_record_id_scoreanalysis", record_id),
    )

# ------------------------------
# 学习行为模型
# ------------------------------

class PracticeRecord(Base):
    """刷题记录表"""
    __tablename__ = "practice_record"

    record_id = Column(Integer, primary_key=True, autoincrement=True, comment="刷题记录ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    question_id = Column(BigInteger, ForeignKey("question_bank.question_id"), nullable=False, comment="题目ID")
    subject_id = Column(Integer, ForeignKey("question_subject.subject_id"), comment="科目ID")
    type_id = Column(Integer, ForeignKey("question_type.type_id"), comment="题型ID")
    answer = Column(Text, comment="用户答案")
    is_correct = Column(Integer, nullable=False, comment="是否正确")
    practice_time = Column(DateTime, default=datetime.now, comment="刷题时间")
    practice_date = Column(Date, comment="刷题日期（用于按日统计）")
    time_spent = Column(Integer, comment="耗时（秒）")
    source_type = Column(String(50), comment="刷题来源（随机练习/章节练习/错题复习/快速练习/历年试卷/智能组卷）")
    # 练习范围（考点 / 子科目 / 「其他（未细分）」收容）。
    # 这四列在库里早已存在，但 ORM 一直没有声明——这正是历史 practice_record
    # 的 scope_name 恒为 NULL、"练习记录"只能显示「其他」的根因。
    scope_type = Column(String(20), comment="范围类型：point/subcategory/fallback/subject")
    scope_id = Column(Integer, comment="范围ID（考点ID或子科目ID）")
    scope_name = Column(String(100), comment="范围名称（冗余存储，便于历史记录展示）")
    sub_category_id = Column(Integer, comment="子科目ID")

    user = relationship("SysUser")
    question = relationship("QuestionBank")
    subject = relationship("QuestionSubject")
    question_type = relationship("QuestionType")

    __table_args__ = (
        Index("idx_user_id_practicerecord", user_id),
        Index("idx_question_id_practicerecord", question_id),
        Index("idx_practice_time", practice_time),
        Index("idx_practice_date", practice_date),
        # 目标进度与全时段统计都按「某用户 + 某日期区间 + 某科目」聚合，
        # 现有单列索引无法同时命中这三个条件，会退化为扫描 user_id 后再过滤。
        # 该复合索引顺序与查询的等值/范围条件顺序一致（user_id 等值 →
        # practice_date 范围 → subject_id 分组）。
        Index(
            "idx_user_date_subject_practicerecord",
            user_id,
            practice_date,
            subject_id,
        ),
    )

class SmartExamRecord(Base):
    """智能组卷练习记录表"""
    __tablename__ = "smart_exam_record"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="记录ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    paper_id = Column(Integer, ForeignKey("exam_paper.paper_id"), nullable=False, comment="试卷ID")
    exam_record_id = Column(Integer, ForeignKey("exam_record.record_id"), nullable=True, comment="关联考试记录ID（提交后创建）")
    paper_name = Column(String(200), comment="试卷名称快照")
    subject_mode = Column(String(20), comment="科目模式: xingce/shenlun/gongzhuan/mixed")
    total_questions = Column(Integer, default=0, comment="总题数")
    completed_count = Column(Integer, default=0, comment="已答题数")
    total_score = Column(DECIMAL(10, 2), default=0.00, comment="试卷总分")
    earned_score = Column(DECIMAL(10, 2), nullable=True, comment="得分")
    status = Column(String(20), default="incomplete", comment="状态: incomplete/completed")
    current_index = Column(Integer, default=0, comment="当前答题索引（断点续答）")
    answers_json = Column(Text, comment="已作答答案JSON快照")
    marked_questions = Column(Text, comment="标记题目ID列表JSON")
    time_spent = Column(Integer, default=0, comment="已用时间（秒）")
    start_time = Column(DateTime, comment="开始时间")
    end_time = Column(DateTime, comment="完成时间")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")

    user = relationship("SysUser")
    paper = relationship("ExamPaper", foreign_keys=[paper_id])

    __table_args__ = (
        Index("idx_smart_user_id", user_id),
        Index("idx_smart_paper_id", paper_id),
        Index("idx_smart_status", status),
        Index("idx_smart_create_time", create_time),
    )

class WrongQuestionPersonal(Base):
    """个人错题集表"""
    __tablename__ = "wrong_question_personal"
    
    wrong_id = Column(Integer, primary_key=True, autoincrement=True, comment="错题ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    question_id = Column(BigInteger, ForeignKey("question_bank.question_id"), nullable=False, comment="题目ID")
    subject_id = Column(Integer, ForeignKey("question_subject.subject_id"), comment="科目ID")
    collection_type = Column(Enum("WRONG", "FAVORITE", "ESSAY"), default="WRONG", comment="收藏类型")
    error_count = Column(Integer, default=1, comment="错误次数")
    mastery_level = Column(Enum("UNMASTERED", "PARTIAL", "MASTERED"), default="UNMASTERED", comment="掌握程度")
    is_cut = Column(Integer, default=0, comment="是否已斩题")
    accuracy_rate = Column(DECIMAL(5, 2), default=0.00, comment="正确率")
    cut_time = Column(DateTime, comment="斩题时间")
    auto_delete_time = Column(DateTime, comment="自动删除时间")
    review_count = Column(Integer, default=0, comment="复习次数")
    correct_count = Column(Integer, default=0, comment="答对次数（用于答对3次自动斩题）")
    last_review_time = Column(DateTime, comment="最后复习时间")
    # 遗忘曲线排程（模块4 P4）：SM-2 简化版
    next_review_at = Column(DateTime, comment="下次复习时间")
    review_ease = Column(Float, default=2.5, comment="难度因子（SM-2 ease）")
    review_interval_days = Column(Integer, default=1, comment="当前复习间隔（天）")
    review_reps = Column(Integer, default=0, comment="连续答对轮次")
    user_answer = Column(Text, comment="用户最近一次复习的答案")
    note = Column(Text, comment="备注")
    status = Column(Integer, default=1, comment="状态")
    add_time = Column(DateTime, default=datetime.now, comment="添加时间")
    
    user = relationship("SysUser")
    question = relationship("QuestionBank")
    
    __table_args__ = (
        UniqueConstraint("user_id", "question_id", "collection_type", name="uk_user_question"),
        Index("idx_user_id_wrongquestionpersonal", user_id),
        Index("idx_question_id_wrongquestionpersonal", question_id),
        Index("idx_mastery_level", mastery_level),
    )

class VideoWatchRecord(Base):
    """视频观看记录表"""
    __tablename__ = "video_watch_record"
    
    record_id = Column(Integer, primary_key=True, autoincrement=True, comment="观看记录ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    question_id = Column(BigInteger, ForeignKey("question_bank.question_id"), nullable=False, comment="题目ID")
    video_url = Column(String(500), nullable=False, comment="视频地址")
    watch_duration = Column(Integer, default=0, comment="观看时长")
    total_duration = Column(Integer, nullable=False, comment="视频总时长")
    completion_rate = Column(DECIMAL(5, 2), default=0.00, comment="完成率")
    is_completed = Column(Integer, default=0, comment="是否看完")
    watch_time = Column(DateTime, default=datetime.now, comment="观看时间")
    
    user = relationship("SysUser")
    question = relationship("QuestionBank")
    
    __table_args__ = (
        Index("idx_user_id_videowatchrecord", user_id),
        Index("idx_question_id_videowatchrecord", question_id),
        Index("idx_watch_time", watch_time),
    )

# ------------------------------
# 互动社区模型
# ------------------------------

class ForumPost(Base):
    """论坛帖子表"""
    __tablename__ = "forum_post"
    
    post_id = Column(Integer, primary_key=True, autoincrement=True, comment="帖子ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="发帖人ID")
    title = Column(String(200), nullable=False, comment="标题")
    content = Column(Text, nullable=False, comment="内容")
    # 正文格式（2026-11-03）：TEXT = 纯文本/表情包占位符（历史数据）；HTML = 富文本（已消毒）
    # 用显式列而不是「正则猜是不是 HTML」，避免正文里出现 '<' 的纯文本被误判成标记。
    content_format = Column(String(8), default="TEXT", nullable=False, comment="正文格式 TEXT/HTML")
    # AI 标题标记（2026-11-03）：1 = 标题由大模型按正文生成，前端展示时加「AI生成」前缀
    ai_title = Column(Integer, default=0, nullable=False, comment="标题是否由 AI 生成(0/1)")
    # AI 标题开关（2026-11-04 v4）：记录发帖人是否允许 AI 总结标题，默认允许
    ai_title_enabled = Column(Integer, default=1, nullable=False, comment="是否允许AI总结标题(0/1)")
    share_type = Column(Enum("EXPERIENCE", "RESOURCE", "DISCUSSION", "FEELING", "QUESTION"), default="EXPERIENCE", comment="分享类型")
    tags = Column(String(500), comment="标签")
    is_top = Column(Integer, default=0, comment="是否置顶")
    # 置顶到期时间（2026-11-10）：NULL = 永久置顶；到点由调度任务自动取消
    pin_until = Column(DateTime, comment="置顶到期时间，NULL=永久")
    is_essence = Column(Integer, default=0, comment="是否精华")
    like_count = Column(Integer, default=0, comment="点赞数")
    comment_count = Column(Integer, default=0, comment="评论数")
    view_count = Column(Integer, default=0, comment="浏览量")
    collect_count = Column(Integer, default=0, comment="收藏数")
    status = Column(Enum("NORMAL", "DELETED", "BLOCKED"), default="NORMAL", comment="状态")
    attachments = Column(JSON, comment="附件列表JSON:[{name,url,size,type}]")
    # === P1 个性化/互动扩展 ===
    title_color = Column(String(16), default="default", comment="标题颜色 token")
    is_locked = Column(Integer, default=0, comment="是否关闭评论 0否/1是")
    question_id = Column(BigInteger, comment="关联题目ID")
    feedback_id = Column(BigInteger, comment="关联反馈工单ID")
    # === P3 可见范围（2026-10-26）===
    visibility = Column(String(16), default="ALL", comment="可见范围: ALL 全校 | CLASSES 指定班级")
    visible_classes = Column(JSON, comment="可见班级名列表 JSON，visibility=CLASSES 时生效")
    last_activity_time = Column(DateTime, default=datetime.now, comment="最后活跃时间")
    deleted_by = Column(BigInteger, comment="删除人ID")
    deleted_reason = Column(String(200), comment="删除原因")
    deleted_at = Column(DateTime, comment="删除时间")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")

    user = relationship("SysUser")

    __table_args__ = (
        Index("idx_user_id_forumpost", user_id),
        Index("idx_create_time", create_time),
        Index("idx_status_forumpost", status),
        Index("idx_status_top_time", status, is_top, create_time),
        Index("idx_post_activity", status, last_activity_time),
    )

class ForumComment(Base):
    """论坛评论表"""
    __tablename__ = "forum_comment"
    
    comment_id = Column(Integer, primary_key=True, autoincrement=True, comment="评论ID")
    post_id = Column(BigInteger, ForeignKey("forum_post.post_id"), nullable=False, comment="帖子ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="评论人ID")
    parent_comment_id = Column(BigInteger, ForeignKey("forum_comment.comment_id"), comment="父评论ID")
    content = Column(Text, nullable=False, comment="评论内容")
    # 评论正文格式（2026-11-03）：与 forum_post.content_format 同一套语义
    content_format = Column(String(8), default="TEXT", nullable=False, comment="正文格式 TEXT/HTML")
    like_count = Column(Integer, default=0, comment="点赞数")
    status = Column(Integer, default=1, comment="状态 1正常/0删除/2隐藏")
    # === P1 评论区扩展 ===
    is_pinned = Column(Integer, default=0, comment="是否置顶 0否/1是")
    reply_to_user_id = Column(BigInteger, comment="回复目标用户ID")
    attachments = Column(JSON, comment="评论附件 JSON:[{name,url,size,type}]")
    deleted_by = Column(BigInteger, comment="删除/隐藏操作人ID")
    deleted_reason = Column(String(200), comment="删除/隐藏原因")
    deleted_at = Column(DateTime, comment="删除/隐藏时间")
    create_time = Column(DateTime, default=datetime.now, comment="评论时间")
    
    post = relationship("ForumPost")
    user = relationship("SysUser")
    parent_comment = relationship("ForumComment", remote_side=[comment_id])
    
    __table_args__ = (
        Index("idx_post_id", post_id),
        Index("idx_user_id_forumcomment", user_id),
        Index("idx_parent_comment", parent_comment_id),
    )

# ------------------------------
# 积分与任务模型
# ------------------------------

class CoinRecord(Base):
    """金币记录表"""
    __tablename__ = "coin_record"
    
    record_id = Column(Integer, primary_key=True, autoincrement=True, comment="记录ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    coin_change = Column(Integer, nullable=False, comment="金币变化")
    current_balance = Column(Integer, nullable=False, comment="当前余额")
    # 注意：transaction_type 落库是 VARCHAR(5)，只能放 GAIN/SPEND；
    # 金币到期用 SPEND + source_type=EXPIRY 表达（2026-11-04 M1）
    transaction_type = Column(Enum("GAIN", "SPEND"), nullable=False, comment="交易类型")
    source_type = Column(Enum("CHECKIN", "TASK", "EXAM", "SYSTEM", "PURCHASE", "RANDOM_TASK", "GOAL", "SHOP", "EXPIRY"), comment="来源/用途")
    related_id = Column(BigInteger, comment="关联ID")
    description = Column(String(500), comment="描述")
    transaction_time = Column(DateTime, default=datetime.now, comment="交易时间")
    
    user = relationship("SysUser")
    
    __table_args__ = (
        Index("idx_user_id_coinrecord", user_id),
        Index("idx_transaction_time", transaction_time),
        Index("idx_source_type", source_type),
    )

class ShopProduct(Base):
    """金币商城商品表"""
    __tablename__ = "shop_products"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="商品ID")
    name = Column(String(200), nullable=False, comment="商品名称")
    category = Column(String(20), default="", comment="分类: 限定称号/专属头像框")
    product_type = Column(String(20), default="virtual", comment="类型: virtual/physical")
    coin_price = Column(Integer, nullable=False, default=0, comment="金币价格")
    cash_price = Column(DECIMAL(10, 2), nullable=True, comment="现金价格(后置预留)")
    stock = Column(Integer, default=-1, comment="库存(-1=不限)")
    image_url = Column(String(300), default="", comment="封面图(emoji或URL)")
    description = Column(Text, comment="商品详情")
    deliverable_type = Column(String(30), default="none", comment="权益类型: title/avatar_frame")
    deliverable_payload = Column(JSON, comment="权益参数JSON")
    status = Column(String(20), default="on_sale", comment="状态: on_sale/off_shelf")
    sort_order = Column(Integer, default=0, comment="排序")
    # ===== 金币购 M1（2026-11-04）：分层商品池 =====
    tier = Column(String(16), default="small", comment="价格区间: small/mid/large")
    cost_estimate = Column(DECIMAL(10, 2), nullable=True, comment="成本估算(元)，用于预算监控")
    shelf_priority = Column(String(2), default="P3", comment="上架优先级 P1/P2/P3")
    min_stock_alert = Column(Integer, default=5, comment="库存低于该值触发预警")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")

    __table_args__ = (
        Index("idx_shop_product_status", status),
        Index("idx_shop_product_category", category),
        Index("idx_shop_product_tier", tier),
    )


class CoinLot(Base):
    """金币批次（2026-11-04 M1）。

    为什么需要批次：金币要有 12 个月有效期，就必须知道"每笔金币什么时候发、还剩多少"。
    单一余额列无法表达到期，所以发放时落一条批次，消费时按 FIFO（先到期先花）扣减。
    `sys_user.total_coins` 仍作为冗余余额用于展示，扣减时与批次同事务双写。
    """

    __tablename__ = "coin_lot"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="批次ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    amount = Column(Integer, nullable=False, comment="发放数量")
    remaining = Column(Integer, nullable=False, comment="剩余可消费数量")
    source_type = Column(String(32), default="TASK", comment="来源: TASK/ACHIEVEMENT/CHECKIN/ADMIN/...")
    related_id = Column(Integer, nullable=True, comment="来源记录ID")
    description = Column(String(200), default="", comment="描述")
    available_at = Column(DateTime, default=datetime.now, comment="可消费时间")
    expire_at = Column(DateTime, nullable=False, comment="过期时间")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")

    __table_args__ = (
        Index("idx_coin_lot_user", user_id),
        Index("idx_coin_lot_expire", expire_at),
    )


class Coupon(Base):
    """折扣券模板（2026-11-04 M1，供 C 类场景任务与到期兜底使用）"""

    __tablename__ = "coupon"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="券ID")
    code = Column(String(64), unique=True, nullable=False, comment="券码（唯一）")
    title = Column(String(120), nullable=False, comment="券名称")
    discount_type = Column(String(16), default="rate", comment="类型: rate 折扣 / amount 立减")
    discount_value = Column(DECIMAL(10, 2), nullable=False, comment="折扣率(0.8)或立减金额(元)")
    scope = Column(String(32), default="product", comment="适用范围: product/category/tier")
    scope_value = Column(String(64), default="", comment="范围取值：商品ID/分类/区间")
    coin_only = Column(Integer, default=1, comment="是否仅纯金币兑换可用(0/1)")
    valid_from = Column(DateTime, default=datetime.now, comment="生效时间")
    valid_to = Column(DateTime, nullable=True, comment="失效时间（空=长期）")
    stock = Column(Integer, default=-1, comment="可发放数量(-1=不限)")
    status = Column(String(16), default="active", comment="状态: active/disabled")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")

    __table_args__ = (Index("idx_coupon_status", status),)


class CouponGrant(Base):
    """用户持有的券（发券记录 + 使用状态）"""
    __tablename__ = "coupon_grant"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="发放ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    coupon_id = Column(Integer, ForeignKey("coupon.id"), nullable=False, comment="券ID")
    status = Column(String(16), default="unused", comment="状态: unused/used/expired")
    granted_at = Column(DateTime, default=datetime.now, comment="发放时间")
    used_at = Column(DateTime, nullable=True, comment="使用时间")
    exchange_id = Column(Integer, nullable=True, comment="使用于哪笔兑换")
    source = Column(String(32), default="TASK", comment="来源: TASK/COMPENSATE/ADMIN")

    __table_args__ = (
        Index("idx_coupon_grant_user", user_id),
        Index("idx_coupon_grant_status", status),
    )


class ShopCode(Base):
    """商品卡密池（2026-11-05 M1.5）。

    为什么需要：视频会员/电商卡这类商品兑换后必须给用户一串可用的码。
    兑换时从本表按"最早入库"原子领取一条，写回 `coin_exchanges.delivered_code`；
    没有可用码就**在扣币前拒绝兑换**，避免再出现"扣了币却没有任何交付物"。
    """

    __tablename__ = "shop_code"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="码ID")
    product_id = Column(Integer, ForeignKey("shop_products.id"), nullable=False, comment="商品ID")
    code = Column(String(128), nullable=False, unique=True, comment="卡密/兑换码")
    status = Column(String(16), default="available", comment="状态: available/assigned/disabled")
    assigned_user_id = Column(BigInteger, nullable=True, comment="领取用户ID")
    assigned_at = Column(DateTime, nullable=True, comment="领取时间")
    exchange_id = Column(Integer, nullable=True, comment="关联兑换单ID")
    batch_no = Column(String(64), default="", comment="入库批次（便于问题追溯）")
    created_at = Column(DateTime, default=datetime.now, comment="入库时间")

    __table_args__ = (
        Index("idx_shop_code_product_status", product_id, status),
    )


class ShopOption(Base):
    """商城可选项（2026-11-05）：商品分类 / 权益类型，支持管理员自定义。

    单独建表的原因：分类会随运营不断新增（如「警大文创」），
    写死在下拉框里每次都要改前端代码。
    """

    __tablename__ = "shop_option"

    id = Column(Integer, primary_key=True, autoincrement=True)
    kind = Column(String(24), nullable=False, comment="category 分类 / deliverable_type 权益类型")
    value = Column(String(32), nullable=False, comment="存库值")
    label = Column(String(32), default="", comment="展示名")
    sort_order = Column(Integer, default=0)
    custom = Column(Integer, default=0, comment="是否管理员自定义")
    created_at = Column(DateTime, default=datetime.now)

    __table_args__ = (
        UniqueConstraint("kind", "value", name="uk_shop_option"),
        Index("idx_shop_option_kind", kind),
    )


class CoinExchange(Base):
    """金币兑换记录表"""

    __tablename__ = "coin_exchanges"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="兑换ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    product_id = Column(Integer, comment="商品ID")
    product_name = Column(String(200), comment="商品名称快照")
    product_type = Column(String(20), comment="商品类型快照")
    coin_cost = Column(Integer, nullable=False, default=0, comment="消耗金币")
    cash_cost = Column(DECIMAL(10, 2), nullable=True, comment="现金支付(后置预留)")
    status = Column(String(20), default="completed", comment="状态: pending/completed/refunded")
    deliverable_type = Column(String(30), comment="权益类型快照")
    deliverable_payload = Column(JSON, comment="权益参数快照")
    # ===== M1.5（2026-11-05）：交付物，解决"扣了币看不到东西" =====
    delivered_code = Column(String(128), nullable=True, comment="发放的卡密/兑换码（code 类商品）")
    delivered_at = Column(DateTime, nullable=True, comment="交付时间")
    shipped_at = Column(DateTime, nullable=True, comment="实物发货时间（manual 类商品）")
    request_id = Column(String(64), nullable=False, comment="幂等键(客户端请求ID)")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")
    completed_at = Column(DateTime, comment="完成时间")

    user = relationship("SysUser")

    __table_args__ = (
        UniqueConstraint("request_id", name="uk_coin_exchange_request"),
        Index("idx_coin_exchange_user", user_id),
        Index("idx_coin_exchange_product", product_id),
    )


class DailyCheckin(Base):
    """每日签到表"""
    __tablename__ = "daily_checkin"
    
    checkin_id = Column(Integer, primary_key=True, autoincrement=True, comment="签到ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    checkin_date = Column(String(10), nullable=False, comment="签到日期")
    checkin_time = Column(DateTime, default=datetime.now, comment="签到时间")
    continuous_days = Column(Integer, default=1, comment="连续签到天数")
    total_days = Column(Integer, default=1, comment="累计签到天数")
    has_makeup = Column(Integer, default=0, comment="是否补签")
    coin_reward = Column(Integer, default=0, comment="金币奖励")
    streak_bonus = Column(Integer, default=0, comment="连续奖励")
    makeup_card_count = Column(Integer, default=0, comment="补签卡数量")
    practice_count_after_checkin = Column(Integer, default=0, comment="签到后做题量")
    
    user = relationship("SysUser")
    
    __table_args__ = (
        UniqueConstraint("user_id", "checkin_date", name="uk_user_date"),
        Index("idx_user_date", user_id, checkin_date),
        Index("idx_checkin_date", checkin_date),
    )


# ------------------------------
# 学习目标模型
# ------------------------------

class StudyGoal(Base):
    """学习目标表"""
    __tablename__ = "study_goal"

    goal_id = Column(Integer, primary_key=True, autoincrement=True, comment="目标ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    title = Column(String(200), nullable=False, comment="目标标题")
    description = Column(String(500), comment="目标描述")
    goal_type = Column(Enum("DAILY", "WEEKLY", "MONTHLY", "CUSTOM"), default="DAILY", comment="目标类型")
    target_count = Column(Integer, nullable=False, default=0, comment="目标数量")
    current_count = Column(Integer, default=0, comment="当前完成数")
    # 今日学习科目：0=混科（不限定科目），>0=单科 subject_id
    subject_mode = Column(Integer, default=0, comment="今日学习科目 0混科/>0单科subject_id")
    # 单日预期学习时长（分钟），0=未设置
    expected_minutes = Column(Integer, default=0, comment="单日预期学习时长(分钟)")
    deadline = Column(DateTime, comment="截止时间")
    priority = Column(Integer, default=1, comment="优先级 1低/2中/3高")
    is_completed = Column(Integer, default=0, comment="是否完成")
    completed_time = Column(DateTime, comment="完成时间")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")
    status = Column(Integer, default=1, comment="状态 1正常/0删除")

    # === 金币购：四维加权奖励字段 ===
    base_reward = Column(Integer, default=20, comment="基础奖励金币")
    reward_coins = Column(Integer, default=0, comment="最终发放金币")
    difficulty_factor = Column(Float, default=1.0, comment="难度系数")
    quality_score = Column(Float, default=0.0, comment="质量分")
    persistence_score = Column(Float, default=0.0, comment="坚持分")
    improvement_score = Column(Float, default=0.0, comment="进步分")
    baseline_accuracy = Column(Float, default=0.0, comment="基线正确率(创建时快照)")
    baseline_count = Column(Integer, default=0, comment="基线做题量(创建时快照)")

    # === 学习计划（模块4）：AI 生成的计划归属与排序 ===
    plan_id = Column(Integer, default=None, comment="所属学习计划ID（AI生成，同一计划共享）")
    sort_order = Column(Integer, default=0, comment="计划内任务排序")
    plan_meta = Column(Text, comment="计划元数据JSON(summary/phases/tips)")

    # === 模块4 v2 每日任务闭环 ===
    task_date = Column(String(10), nullable=True, comment="任务归属日期 YYYY-MM-DD（按日滚动）")
    coin_reward = Column(Integer, default=0, comment="完成可领取金币（生成时按规则分配）")
    coin_claimed = Column(Integer, default=0, comment="金币领取状态 0未领/1已领")

    user = relationship("SysUser")

    __table_args__ = (
        Index("idx_user_id_studygoal", user_id),
        Index("idx_goal_type", goal_type),
        Index("idx_is_completed_studygoal", is_completed),
        Index("idx_deadline", deadline),
        Index("idx_plan_id", plan_id),
    )


class PlanAdjustment(Base):
    """模块4 v2 - AI 调整计划记录（可干预：调整原因+调整内容+应用状态）"""
    __tablename__ = "plan_adjustment"

    adjust_id = Column(Integer, primary_key=True, autoincrement=True, comment="调整记录ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    plan_id = Column(Integer, nullable=True, comment="被调整计划ID")
    reason = Column(String(300), comment="调整原因（用户指令）")
    adjustment = Column(Text, comment="调整内容（JSON: summary+adjustments）")
    apply_flag = Column(Integer, default=1, comment="是否已应用到计划 1是/0否")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")

    __table_args__ = (
        Index("idx_adjust_user_plan", user_id, plan_id),
    )


class PolicePost(Base):
    """模块7 v2 - 公安联考岗位库（选岗顾问数据支撑）"""
    __tablename__ = "police_post"

    post_id = Column(Integer, primary_key=True, autoincrement=True, comment="岗位ID")
    region = Column(String(60), comment="招录地区/单位")
    post_type = Column(String(30), comment="岗位类型：综合/执法/技术")
    profession = Column(String(120), comment="专业要求（可含多个，顿号分隔）")
    education = Column(String(30), comment="学历要求")
    sex_require = Column(String(20), comment="性别要求：不限/男/女")
    plan_count = Column(Integer, default=0, comment="招录人数")
    ratio = Column(String(30), comment="竞争比（如 1:12）")
    source = Column(String(200), comment="数据来源（官方公告等）")
    recruitment_id = Column(Integer, ForeignKey("recruitment_info.recruitment_id"), nullable=True)
    job_code = Column(String(100), comment="职位代码")
    job_name = Column(String(200), comment="职位名称")
    employer = Column(String(200), comment="招录单位")
    province = Column(String(50), comment="省份")
    city = Column(String(50), comment="地市")
    category = Column(String(50), comment="考试类型")
    education_req = Column(String(200), comment="学历要求")
    major_req = Column(Text, comment="专业要求原文")
    major_categories = Column(JSON, comment="专业大类/专业列表")
    political_req = Column(String(50), comment="政治面貌")
    fresh_grad_req = Column(String(50), comment="应届要求")
    grassroots_years = Column(Integer, comment="基层年限")
    age_req = Column(String(100), comment="年龄要求")
    physical_req = Column(Text, comment="体能/体检要求")
    other_req = Column(Text, comment="其他要求")
    registration_start = Column(String(20))
    registration_end = Column(String(20))
    exam_date = Column(String(20))
    official_url = Column(String(500))
    timeline_data = Column(JSON, comment="时间节点 JSON")
    history_data = Column(JSON, comment="历年考情摘要")
    exam_tags = Column(JSON, comment="大纲标签")
    evidence_json = Column(JSON, comment="字段原文证据")
    parse_status = Column(String(20), default="pending")
    parse_confidence = Column(Float)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)
    status = Column(Integer, default=1, comment="1有效/0停用")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")

    __table_args__ = (
        Index("idx_post_region", region),
        Index("idx_post_type", post_type),
        Index("idx_post_education", education),
    )


# ------------------------------
# 媒体资源模型
# ------------------------------

class VideoResource(Base):
    """视频资源表"""
    __tablename__ = "video_resource"
    
    video_id = Column(Integer, primary_key=True, autoincrement=True, comment="视频ID")
    question_id = Column(BigInteger, ForeignKey("question_bank.question_id"), comment="关联题目ID")
    title = Column(String(200), nullable=False, comment="视频标题")
    original_filename = Column(String(200), comment="原始文件名")
    storage_path = Column(String(500), nullable=False, comment="存储路径")
    thumbnail_path = Column(String(500), comment="封面路径")
    duration = Column(Integer, nullable=False, comment="时长")
    file_size = Column(BigInteger, nullable=False, comment="文件大小")
    format = Column(String(20), comment="格式")
    resolution = Column(String(20), comment="分辨率")
    bitrate = Column(Integer, comment="码率")
    status = Column(Enum("UPLOADING", "PROCESSING", "COMPLETED", "FAILED"), default="UPLOADING", comment="状态")
    create_time = Column(DateTime, default=datetime.now, comment="上传时间")
    process_time = Column(DateTime, comment="处理完成时间")
    
    question = relationship("QuestionBank")
    
    __table_args__ = (
        Index("idx_question_id_videoresource", question_id),
        Index("idx_status_videoresource", status),
    )

class FileResource(Base):
    """文件资源表"""
    __tablename__ = "file_resource"
    
    file_id = Column(Integer, primary_key=True, autoincrement=True, comment="文件ID")
    title = Column(String(200), comment="文件标题")
    original_filename = Column(String(200), nullable=False, comment="原始文件名")
    storage_path = Column(String(500), nullable=False, comment="存储路径")
    file_type = Column(Enum("DOC", "PDF", "IMAGE", "OTHER"), comment="文件类型")
    file_size = Column(BigInteger, nullable=False, comment="文件大小")
    mime_type = Column(String(100), comment="MIME类型")
    uploader_id = Column(BigInteger, ForeignKey("sys_user.user_id"), comment="上传人ID")
    status = Column(Integer, default=1, comment="状态")
    create_time = Column(DateTime, default=datetime.now, comment="上传时间")
    
    uploader = relationship("SysUser")
    
    __table_args__ = (
        Index("idx_uploader_id", uploader_id),
        Index("idx_file_type", file_type),
    )

# ------------------------------
# 系统配置模型
# ------------------------------

class SysConfig(Base):
    """系统配置表"""
    __tablename__ = "sys_config"
    
    config_id = Column(Integer, primary_key=True, autoincrement=True, comment="配置ID")
    config_key = Column(String(100), unique=True, nullable=False, comment="配置键")
    config_value = Column(Text, comment="配置值")
    config_desc = Column(String(500), comment="配置描述")
    config_type = Column(Enum("STRING", "NUMBER", "JSON", "BOOLEAN"), default="STRING", comment="配置类型")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")
    
    __table_args__ = (
        Index("idx_config_key", config_key),
    )

class SysOperationLog(Base):
    """操作日志表"""
    __tablename__ = "sys_operation_log"
    
    log_id = Column(Integer, primary_key=True, autoincrement=True, comment="日志ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), comment="操作人ID")
    user_name = Column(String(100), comment="操作人姓名")
    user_role = Column(String(50), comment="操作人角色")
    operation_type = Column(String(50), comment="操作类型")
    module_name = Column(String(100), comment="模块名称")
    operation_desc = Column(String(500), comment="操作描述")
    request_method = Column(String(10), comment="请求方法")
    request_url = Column(String(500), comment="请求URL")
    request_params = Column(Text, comment="请求参数")
    response_result = Column(Text, comment="响应结果")
    ip_address = Column(String(50), comment="IP地址")
    operation_time = Column(DateTime, default=datetime.now, comment="操作时间")
    duration = Column(Integer, comment="耗时")
    
    user = relationship("SysUser")
    
    __table_args__ = (
        Index("idx_user_id_sysoperationlog", user_id),
        Index("idx_operation_time", operation_time),
    )

# ------------------------------
# 试卷标签模型（新增）
# ------------------------------

class ExamPaperTag(Base):
    """试卷标签表"""
    __tablename__ = "exam_paper_tag"
    
    tag_id = Column(Integer, primary_key=True, autoincrement=True, comment="标签ID")
    paper_id = Column(BigInteger, ForeignKey("exam_paper.paper_id"), nullable=False, comment="试卷ID")
    exam_year = Column(Integer, comment="考试年份")
    exam_province = Column(String(50), comment="考试省份")
    exam_type = Column(String(50), comment="考试类型（联考/省考/国考）")
    subject_category = Column(Enum("行测", "申论", "公专", "其他"), comment="科目大类")
    is_complete = Column(Integer, default=1, comment="是否完整试卷")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    
    paper = relationship("ExamPaper")
    
    __table_args__ = (
        Index("idx_paper_id_exampapertag", paper_id),
        Index("idx_exam_year", exam_year),
        Index("idx_subject_category", subject_category),
    )

# ------------------------------
# 题目详细分类模型（新增）
# ------------------------------

class QuestionDetailCategory(Base):
    """题目详细分类表"""
    __tablename__ = "question_detail_category"
    
    category_id = Column(Integer, primary_key=True, autoincrement=True, comment="分类ID")
    question_id = Column(BigInteger, ForeignKey("question_bank.question_id"), nullable=False, comment="题目ID")
    
    # 行测细分类
    # 注：科学推理 为实测补充（4 套卷以「科学推理」替代「数量关系」）。
    # 本处必须与 QuestionBank.xingce_subcategory 保持一致 —— 前序 README 根因表
    # 第 1 条即「两处事实来源分裂导致 122 道题型错位」，故两处同步修改。
    xingce_subcategory = Column(Enum(
        "政治理论", "常识判断", "言语理解与表达", "数量关系",
        "判断推理", "资料分析", "知觉速度与准确性", "科学推理",
        "常识", "速度与知觉训练", "语言理解与表达", "无"
    ), default="无", comment="行测细分类型")

    # 申论细分类
    shenlun_subcategory = Column(Enum(
        "归纳概括", "综合分析", "提出对策", "应用文写作", "议论文写作", "无"
    ), default="无", comment="申论细分类型")

    # 公专细分类
    gongzhuan_subcategory = Column(Enum(
        "职业素养", "基础知识", "基本警务能力",
        "法律知识", "业务能力", "无"
    ), default="无", comment="公专细分类型")
    
    # 其他分类
    other_subcategory = Column(String(100), default="无", comment="其他细分类型")
    
    # 题型细分
    question_type_detail = Column(Enum(
        "单选题", "多选题", "不定项", "选择题",
        "写作题", "简答题", "案例分析题", "论述题", "无"
    ), default="选择题", comment="题型详细分类")
    
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    
    question = relationship("QuestionBank")
    
    __table_args__ = (
        UniqueConstraint("question_id", name="uk_question_category"),
        Index("idx_question_id_questiondetailcategory", question_id),
        Index("idx_xingce_sub", xingce_subcategory),
        Index("idx_shenlun_sub", shenlun_subcategory),
        Index("idx_gongzhuan_sub", gongzhuan_subcategory),
    )

# ------------------------------
# 题目图片关联模型（新增）
# ------------------------------

class QuestionImage(Base):
    """题目图片关联表"""
    __tablename__ = "question_image"
    
    image_id = Column(Integer, primary_key=True, autoincrement=True, comment="图片ID")
    question_id = Column(BigInteger, ForeignKey("question_bank.question_id"), nullable=False, comment="题目ID")
    image_path = Column(String(500), nullable=False, comment="图片存储路径")
    image_type = Column(Enum("题干图", "选项图", "解析图", "其他"), default="题干图", comment="图片类型")
    ocr_text = Column(Text, comment="OCR识别文本")
    image_order = Column(Integer, default=0, comment="图片顺序")
    file_size = Column(BigInteger, comment="文件大小")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    
    question = relationship("QuestionBank")
    
    __table_args__ = (
        Index("idx_question_id_questionimage", question_id),
        Index("idx_image_type", image_type),
    )

# ------------------------------
# 题目导入记录模型（新增）
# ------------------------------

class QuestionImportRecord(Base):
    """题目导入记录表"""
    __tablename__ = "question_import_record"
    
    import_id = Column(Integer, primary_key=True, autoincrement=True, comment="导入记录ID")
    paper_id = Column(BigInteger, ForeignKey("exam_paper.paper_id"), comment="关联试卷ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="导入人ID")
    original_filename = Column(String(200), comment="原始文件名")
    file_type = Column(Enum("WORD", "PDF", "EXCEL", "JSON"), comment="文件类型")
    total_questions = Column(Integer, default=0, comment="识别题目总数")
    success_count = Column(Integer, default=0, comment="成功入库数")
    failed_count = Column(Integer, default=0, comment="失败数")
    duplicate_count = Column(Integer, default=0, comment="重复题目数")
    import_status = Column(Enum("PARSING", "PREVIEW", "CONFIRMED", "COMPLETED", "FAILED"), default="PARSING", comment="导入状态")
    preview_data = Column(JSON, comment="预览数据")
    error_messages = Column(JSON, comment="错误信息")
    import_time = Column(DateTime, default=datetime.now, comment="导入时间")
    complete_time = Column(DateTime, comment="完成时间")
    # 2026-09-29 新增：异步解析真实进度（由 _process_import_async 写、状态接口读）
    progress_percent = Column(Integer, default=0, comment="解析进度 0-100")
    current_phase = Column(String(50), comment="当前阶段标识")
    
    paper = relationship("ExamPaper")
    user = relationship("SysUser")
    
    __table_args__ = (
        Index("idx_user_id_questionimportrecord", user_id),
        Index("idx_paper_id_questionimportrecord", paper_id),
        Index("idx_import_status", import_status),
        Index("idx_import_time", import_time),
    )

# ------------------------------
# 班级模型（新增）
# ------------------------------

class Banji(Base):
    """班级表"""
    __tablename__ = "banji"
    
    class_id = Column(Integer, primary_key=True, autoincrement=True, comment="班级ID")
    class_name = Column(String(100), nullable=False, comment="班级名称")
    school = Column(String(100), comment="学校名称")
    teacher_id = Column(BigInteger, ForeignKey("sys_user.user_id"), comment="班主任ID")
    student_count = Column(Integer, default=0, comment="学生数量")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    status = Column(Integer, default=1, comment="状态")
    
    teacher = relationship("SysUser", foreign_keys=[teacher_id])
    
    __table_args__ = (
        Index("idx_teacher_id_banji", teacher_id),
        Index("idx_school", school),
    )

# ------------------------------
# 论坛点赞模型（新增）
# ------------------------------

class ForumLike(Base):
    """论坛点赞表"""
    __tablename__ = "forum_like"
    
    like_id = Column(Integer, primary_key=True, autoincrement=True, comment="点赞ID")
    post_id = Column(BigInteger, ForeignKey("forum_post.post_id"), comment="帖子ID")
    comment_id = Column(BigInteger, ForeignKey("forum_comment.comment_id"), comment="评论ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    reaction_code = Column(String(16), default="like", comment="表情反应码: like/love/haha/wow/sad/angry")
    create_time = Column(DateTime, default=datetime.now, comment="点赞时间")
    
    post = relationship("ForumPost")
    comment = relationship("ForumComment")
    user = relationship("SysUser")
    
    __table_args__ = (
        UniqueConstraint("post_id", "user_id", name="uk_post_user_like"),
        UniqueConstraint("comment_id", "user_id", name="uk_comment_user_like"),
        Index("idx_post_id_forumlike", post_id),
        Index("idx_comment_id_forumlike", comment_id),
        Index("idx_user_id_forumlike", user_id),
    )


class ForumCommentFavorite(Base):
    """评论收藏表（2026-11-07）。

    与 forum_favorite（帖子收藏）分开，避免 post_id/comment_id 混用。
    """

    __tablename__ = "forum_comment_favorite"

    favorite_id = Column(Integer, primary_key=True, autoincrement=True, comment="收藏ID")
    comment_id = Column(BigInteger, ForeignKey("forum_comment.comment_id"), nullable=False, comment="评论ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    create_time = Column(DateTime, default=datetime.now, comment="收藏时间")

    comment = relationship("ForumComment")
    user = relationship("SysUser")

    __table_args__ = (
        UniqueConstraint("comment_id", "user_id", name="uk_comment_favorite"),
        Index("idx_comment_fav_user", user_id, create_time),
    )


class ForumFavorite(Base):
    """论坛收藏表（P3，2026-10-26）

    与 /api/collection（题目/新闻收藏）互不相干：本表只服务于论坛帖子收藏。
    一个用户对同一帖子只能收藏一次，取消即删除行。
    """
    __tablename__ = "forum_favorite"

    favorite_id = Column(Integer, primary_key=True, autoincrement=True, comment="收藏ID")
    post_id = Column(BigInteger, ForeignKey("forum_post.post_id"), nullable=False, comment="帖子ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    create_time = Column(DateTime, default=datetime.now, comment="收藏时间")

    post = relationship("ForumPost")
    user = relationship("SysUser")

    __table_args__ = (
        UniqueConstraint("post_id", "user_id", name="uk_post_user_favorite"),
        Index("idx_user_id_forumfavorite", user_id),
        Index("idx_post_id_forumfavorite", post_id),
    )


class ForumSticker(Base):
    """论坛表情包（系统内置 + 用户自定义）"""
    __tablename__ = "forum_sticker"

    sticker_id = Column(Integer, primary_key=True, autoincrement=True, comment="表情包ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), comment="上传者ID; NULL=系统内置")
    name = Column(String(50), nullable=False, comment="表情包名称")
    url = Column(String(500), nullable=False, comment="图片URL")
    category = Column(String(16), default="sticker", comment="分类: emoji/sticker")
    sort_order = Column(Integer, default=0, comment="排序")
    enabled = Column(Integer, default=1, comment="是否启用")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")

    __table_args__ = (
        Index("idx_forum_sticker_user", user_id),
        Index("idx_forum_sticker_enabled", enabled),
    )

# ------------------------------
# 全校错题统计模型（新增）
# ------------------------------

class WrongQuestionClass(Base):
    """全校/班级错题统计表"""
    __tablename__ = "wrong_question_class"
    
    stat_id = Column(Integer, primary_key=True, autoincrement=True, comment="统计ID")
    question_id = Column(BigInteger, ForeignKey("question_bank.question_id"), nullable=False, comment="题目ID")
    class_id = Column(BigInteger, ForeignKey("banji.class_id"), comment="班级ID")
    wrong_count = Column(Integer, default=0, comment="错误次数")
    total_attempts = Column(Integer, default=0, comment="总答题次数")
    error_rate = Column(DECIMAL(5, 2), default=0.00, comment="错误率")
    common_mistake = Column(Text, comment="常见错误")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")
    
    question = relationship("QuestionBank")
    banji = relationship("Banji")
    
    __table_args__ = (
        Index("idx_question_id_wrongquestionclass", question_id),
        Index("idx_class_id", class_id),
    )

# ------------------------------
# 历年试卷模型（新增）
# ------------------------------

class YearPaper(Base):
    """历年试卷表"""
    __tablename__ = "year_paper"
    
    year_paper_id = Column(Integer, primary_key=True, autoincrement=True, comment="记录ID")
    record_id = Column(BigInteger, ForeignKey("exam_record.record_id"), nullable=False, unique=True, comment="考试记录ID")
    year = Column(Integer, comment="年份")
    paper_title = Column(String(200), comment="试卷标题")
    subject_category = Column(String(50), comment="科目大类")
    province = Column(String(50), comment="省份")
    exam_type = Column(String(50), comment="考试类型")
    total_score = Column(DECIMAL(10, 2), comment="试卷总分")
    total_questions = Column(Integer, comment="题目总数")
    answer_time = Column(Integer, comment="答题用时")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    
    record = relationship("ExamRecord", uselist=False)
    
    __table_args__ = (
        Index("idx_year", year),
        Index("idx_subject_category_yearpaper", subject_category),
    )

# ------------------------------
# 招聘信息模型（新增）
# ------------------------------

class RecruitmentInfo(Base):
    """招聘信息表"""
    __tablename__ = "recruitment_info"

    recruitment_id = Column(Integer, primary_key=True, autoincrement=True, comment="招聘ID")
    title = Column(String(200), nullable=False, comment="招聘标题")
    organization = Column(String(200), comment="发布单位")
    category = Column(String(50), comment="招聘分类")
    region = Column(String(100), comment="地区")
    content = Column(Text, comment="招聘内容")
    content_html = Column(Text, comment="过滤后的HTML正文")
    requirements = Column(Text, comment="要求")
    images = Column(JSON, comment="图片列表")
    registration_start = Column(String(50), comment="报名开始时间")
    registration_end = Column(String(50), comment="报名截止时间")
    deadline = Column(String(20), comment="截止日期(旧字段)")
    exam_format = Column(String(50), comment="考试方式")
    contact_info = Column(String(200), comment="联系方式")
    tag = Column(String(50), comment="标签")
    tag_color = Column(String(20), comment="标签颜色")
    view_count = Column(Integer, default=0, comment="浏览量")
    url = Column(String(500), comment="原始链接")
    source_url = Column(String(500), comment="官网原文链接（规范化）")
    source_key = Column(String(40), comment="来源代码")
    source_name = Column(String(100), comment="来源显示名")
    raw_hash = Column(String(64), comment="正文归一化哈希")
    parse_status = Column(String(20), default="pending", comment="解析状态")
    parsed_at = Column(DateTime, comment="解析时间")
    parse_confidence = Column(Float, comment="解析置信度")
    attachment_count = Column(Integer, default=0, comment="附件数")
    last_seen_at = Column(DateTime, comment="最后一次在来源出现时间")
    status = Column(Integer, default=1, comment="状态")
    create_time = Column(DateTime, default=datetime.now, comment="入库时间(爬取时刻,非内容发布时间)")
    # 源站真实发布日期。爬虫早已抓到该值但此前从未落库(表无此列)，
    # 导致接口只能按 create_time 排序；而 create_time 是插入时间戳(同批次跨度仅微秒级)，
    # 叠加爬虫按页码 1→5 插入，最终把最旧内容排在最前——即用户所见的"内容永不更新"。
    publish_date = Column(String(20), comment="源站发布日期(YYYY-MM-DD)")

    __table_args__ = (
        Index("idx_category", category),
        Index("idx_region", region),
        Index("idx_create_time_recruitment", create_time),
        Index("idx_publish_date_recruitment", publish_date),
    )

# ------------------------------
# 考试日历模型（新增）
# ------------------------------

class ExamCalendar(Base):
    """考试日历表"""
    __tablename__ = "exam_calendar"

    event_id = Column(Integer, primary_key=True, autoincrement=True, comment="事件ID")
    title = Column(String(200), nullable=False, comment="考试名称")
    exam_date = Column(DateTime, nullable=False, comment="考试日期")
    month = Column(String(2), comment="考试月份")
    day = Column(String(2), comment="考试日")
    province = Column(String(50), comment="省份")
    exam_type = Column(String(50), comment="考试类型")
    exam_format = Column(String(50), comment="考试形式: 笔试/面试/笔试+面试")
    description = Column(Text, comment="考试描述")
    registration_start = Column(DateTime, comment="报名开始时间")
    registration_end = Column(DateTime, comment="报名截止时间")
    url = Column(String(500), comment="原始链接")
    content_html = Column(Text, comment="考试详情HTML")
    recruitment_count = Column(String(20), comment="招聘人数")
    status = Column(Integer, default=1, comment="状态")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")

    __table_args__ = (
        Index("idx_exam_date", exam_date),
        Index("idx_province_examcalendar", province),
    )


class ExamFavorite(Base):
    """考试日历个人收藏表 — 用户关注的考试（供日历默认展示与截止提醒）"""
    __tablename__ = "exam_favorite"
    fav_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False)
    exam_id = Column(Integer, ForeignKey("exam_calendar.event_id"), nullable=False)
    create_time = Column(DateTime, default=datetime.now)
    user = relationship("SysUser")
    exam = relationship("ExamCalendar")
    __table_args__ = (
        UniqueConstraint("user_id", "exam_id", name="uq_user_exam_fav"),
        Index("idx_user_exam_fav", user_id),
        Index("idx_exam_fav_exam", exam_id),
    )


class RecruitmentFavorite(Base):
    """招考信息个人收藏表 — 用户在招考库/日历中星标的公告"""
    __tablename__ = "recruitment_favorite"
    fav_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False)
    job_id = Column(Integer, ForeignKey("recruitment_info.recruitment_id"), nullable=False)
    create_time = Column(DateTime, default=datetime.now)
    user = relationship("SysUser")
    job = relationship("RecruitmentInfo")
    __table_args__ = (
        UniqueConstraint("user_id", "job_id", name="uq_user_recruitment_fav"),
        Index("idx_user_recruitment_fav", user_id),
        Index("idx_recruitment_fav_job", job_id),
    )


class ExamReminder(Base):
    """考试日历截止提醒计划 — 由收藏 + 时间节点自动生成，派发到站内信"""
    __tablename__ = "exam_reminder"
    reminder_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False)
    exam_id = Column(Integer, ForeignKey("exam_calendar.event_id"), nullable=False)
    node_type = Column(String(30), nullable=False, default="registration_end")
    remind_at = Column(DateTime, nullable=False)
    sent_at = Column(DateTime)
    channel = Column(String(20), default="notification")
    status = Column(String(20), default="pending")
    created_at = Column(DateTime, default=datetime.now)
    user = relationship("SysUser")
    exam = relationship("ExamCalendar")
    __table_args__ = (
        UniqueConstraint("user_id", "exam_id", "node_type", "remind_at", name="uq_exam_reminder"),
        Index("idx_exam_reminder_due", remind_at, status),
    )

# ------------------------------
# 备考资料模型 v2.2（重建：subject 三科 / type 四类内容）
# ------------------------------

class StudyMaterial(Base):
    """备考资料表"""
    __tablename__ = "study_material"

    material_id = Column(Integer, primary_key=True, autoincrement=True, comment="资料ID")
    subject = Column(String(20), nullable=False, comment="科目: xingce/shenlun/gongzhuan")
    type = Column(String(20), nullable=False, comment="类型: video_intro/video_advanced/article/card/lecture/paper")
    category = Column(String(50), comment="分类标签(必须是 sub_categories 子类名)")
    point_id = Column(Integer, ForeignKey("knowledge_point.point_id"),
                      comment="考点ID(分类法第三层: 子类→考点→资料)")
    title = Column(String(200), nullable=False, comment="标题")
    summary = Column(String(500), comment="摘要")
    content = Column(Text, comment="文章HTML(bleach消毒后)；卡片时为背面详述")
    card_front = Column(String(200), comment="卡片正面")
    card_back = Column(Text, comment="卡片背面")
    cover_image = Column(String(500), comment="封面图URL")
    video_id = Column(Integer, comment="关联video_resource.video_id")
    duration = Column(Integer, default=0, comment="视频时长(秒)")
    read_time = Column(Integer, default=0, comment="阅读时长(分钟)")
    difficulty = Column(Integer, default=1, comment="难度1-3")
    badge = Column(String(20), comment="徽章: 热门/精华/重要/NEW")
    sort_order = Column(Integer, default=0, comment="排序权重")
    status = Column(Integer, default=1, comment="0下架/1上架")
    view_count = Column(Integer, default=0, comment="浏览量")
    study_count = Column(Integer, default=0, comment="完成人数")
    creator_id = Column(BigInteger, ForeignKey("sys_user.user_id"), comment="创建人")
    source_material_id = Column(BigInteger, comment="领取来源卡片ID(自建为空)")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")
    content_hash = Column(String(64), comment="内容MD5哈希(去重用)")
    # C4（2026-11-08）：试卷人读编号，如 `GZ-2019-BJ-T`（公专-2019-北京-题本）。
    # 与 `exam_paper.paper_code` 同值时即视为"这份资料对应的可作答卷"，见方案 §2.3。
    # 非试卷类资料该列为空；存量行不强制回填（能解析出才写）。
    paper_code = Column(String(50), index=True, comment="试卷人读编号(仅 type=paper)")
    # C2b（2026-11-08）：管理员手工订正的试卷元数据（JSON 文本）。
    # 为什么不再开 6 个列：这些字段只用于展示与筛选，且解析不出的项可以为空；
    # 合并优先级见 `services/paper_registry.paper_block()`（显式值 > 文件名解析 > exam_paper）。
    paper_meta = Column(Text, comment="试卷元数据 JSON：year/region/book_kind/volume/题量/总分/时长")
    # C1（2026-11-08）：讲义大纲（JSON 文本）——`{word_count, chapter_count, chapters:[{level,title}]}`。
    # 为什么存快照而不是每次预览现场解析 docx：列表要显示「N 章 · M 字」，逐行解析太贵；
    # 原件被删/替换时由上传/导入路径重算（见 services/doc_outline.py）。
    doc_meta = Column(Text, comment="讲义大纲 JSON：字数/章节数/章节列表")
    # ID 方案 A（2026-11-08）：列表排序时间。
    # 为什么与 create_time 分开：管理端"恢复回收站资料"要把它放回列表最前面（用户要求），
    # 但"上传时间"列必须保持真实。于是排序键单独一列：平时 == create_time，恢复时刷新为 now。
    # 排序口径：list_time DESC, material_id DESC（material_id 作确定性 tiebreaker，跨页不重不漏）。
    list_time = Column(DateTime, index=True, default=datetime.now,
                       comment="列表排序时间(恢复置顶用，默认=create_time)")
    # 投放位（L1，2026-11-08）：一份试卷资料到底"进资料库"还是"进考试页"，还是两边都放。
    # 为什么单独一列：现状 P5 把"资料上架"和"卷可考"绑死了，导致做不到"只给原卷不给考"
    # 或"只考试不露原卷"。把审批（status）与去向（placement）正交后：
    #   · 资料库可见 = status=1 且 placement ∈ {library, both}
    #   · 考试页可考 = exam_paper.paper_type=PUBLISHED 且 placement ∈ {exam, both}
    # 非试卷类（文章/讲义/卡片/视频）恒为 library —— 它们没有"考试页"这回事。
    # 故意不给 Python 侧默认值（NULL = 未指定），由 `_placement_of()` /
    # `material_paper_sync.placement_of()` 统一归一化：
    #   · 试卷 → 按 both 解释（与改造前行为一致）；
    #   · 非试卷 → 按 library 解释。
    # 为什么不写 `default="library"`：那会让"老代码/ORM 直接建的试卷行"变成"仅资料页"，
    # 上架时不再发布卷 —— 实测会让 5 条既有 P5 用例整片失败（语义回归）。
    placement = Column(String(10), index=True, nullable=True,
                       comment="投放位: exam=仅考试页/library=仅资料页/both=都投/NULL=按类型推断")

    # 专属资料库（2026-11-25，方案 `专属资料库与老师开班发布_实施方案_v1.md`）
    # 为什么要这一列：原来"可见性"只靠 status（上架=所有人可见），做不到"学生自己传的只给自己看"。
    #   · public  = 公共资料（进入资料库/检索，所有学生可见）
    #   · private = 私有资料（仅 owner 自己 + 管理员可见；可被老师发布分享给学生/班级）
    # 默认 public 保证存量数据语义不变；历史学生卡片由迁移脚本改为 private。
    visibility = Column(String(16), nullable=False, default="public", index=True,
                        comment="可见性: public=公共/private=私有")
    # 私有资料的归属人。冗余存一份（= creator_id）是为了让 (owner_id, visibility) 走索引，
    # 列表里"我的专属资料"不用再 join 或扫 creator_id。
    owner_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=True, index=True,
                      comment="归属人(私有资料): 默认等于 creator_id")
    # 需求3（2026-11-26）：删除进回收站，7 天后自动清理（status=-1 + deleted_at 非空）
    deleted_at = Column(DateTime, nullable=True, comment="删除时间(回收站)；超过 7 天清理")

    __table_args__ = (
        Index("idx_subject_type", subject, type),
        Index("idx_status_sort", status, sort_order),
        Index("idx_owner_visibility", owner_id, visibility),
    )


class MaterialPublish(Base):
    """老师把资料发布给「全体 / 班级 / 指定学生」（2026-11-25，专属资料库方案）

    为什么另起一张表而不是复用 `material_share`：
      库里已有一套 `material_share`（B2 的"分享卡片 → 别人领取复制"机制：
      `owner_id / scope(public|org) / status / adopted_count`），与本需求
      "老师定向发布、学生直接可见（不复制）"是两种语义，混用会互相污染。
      所以新表叫 `material_publish`，两者互不影响。

      target_type=all    → 全体学生（target_id 为空）
      target_type=class  → 指定班级（target_id=banji.class_id）
      target_type=user   → 指定学生（target_id=sys_user.user_id）
      撤销 = revoked_at 非空（保留痕迹可审计）。
    """
    __tablename__ = "material_publish"

    publish_id = Column(BigInteger, primary_key=True, autoincrement=True)
    material_id = Column(Integer, ForeignKey("study_material.material_id"), nullable=False, index=True)
    teacher_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, index=True)
    target_type = Column(String(8), nullable=False, comment="all=全体 / class=班级 / user=学生")
    target_id = Column(BigInteger, nullable=True, comment="class_id 或 user_id；all 时为空")
    note = Column(String(200), comment="给同学留的一句话")
    created_at = Column(DateTime, default=datetime.now)
    revoked_at = Column(DateTime, nullable=True, comment="撤销时间，非空=已撤销")
    # D35（2026-11-25）：发布时的作答时间窗（可空=不限）。老师可覆盖考试卷的开考/结束时间。
    publish_start_at = Column(DateTime, nullable=True, comment="开考时间(可空=立即)")
    publish_end_at = Column(DateTime, nullable=True, comment="结束时间(可空=不限)")

    __table_args__ = (
        Index("idx_publish_material", material_id, revoked_at),
        Index("idx_publish_target", target_type, target_id),
    )


class BanjiMember(Base):
    """班级成员（2026-11-25，新表）

    为什么不再只靠 `sys_user.class_name` 字符串：
      原来"谁在这个班"用 `SysUser.class_name == Banji.class_name` 匹配，班级一改名成员就全丢，
      且一个学生无法同时属于多个班。新表按 (class_id, user_id) 存，读时优先本表、
      回落老字符串（双写过渡，见实施方案 §6）。
    """
    __tablename__ = "banji_member"

    member_id = Column(BigInteger, primary_key=True, autoincrement=True)
    class_id = Column(Integer, ForeignKey("banji.class_id"), nullable=False, index=True)
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, index=True)
    joined_at = Column(DateTime, default=datetime.now)

    __table_args__ = (
        Index("idx_member_class_user", class_id, user_id),
    )


class UserMaterialProgress(Base):
    """备考资料学习进度表（每用户每资料一行，UNIQUE 幂等 UPSERT）"""
    __tablename__ = "user_material_progress"

    progress_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False)
    material_id = Column(Integer, ForeignKey("study_material.material_id"), nullable=False)
    status = Column(SmallInteger, default=0, comment="0未学/1学习中/2已完成")
    progress_percent = Column(Float, default=0, comment="0-100")
    is_favorite = Column(Boolean, default=False)
    completed_at = Column(DateTime, comment="完成时间")
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    __table_args__ = (
        UniqueConstraint("user_id", "material_id", name="uq_progress_user_material"),
        Index("idx_progress_user", user_id),
    )


class MaterialImportRecord(Base):
    """备考资料导入记录（内容工厂流水追溯）"""
    __tablename__ = "material_import_record"

    import_id = Column(Integer, primary_key=True, autoincrement=True)
    file_name = Column(String(255), nullable=False, comment="原始文件名")
    file_type = Column(String(10), comment="docx/xlsx/pdf/image")
    file_size = Column(BigInteger, comment="字节")
    parse_mode = Column(String(20), comment="sync / async(mineru)")
    parse_status = Column(String(20), default="pending", comment="pending/processing/success/failed/consumed")
    parse_result = Column(Text, comment="JSON结构化产物快照")
    error_message = Column(String(1000), comment="失败原因")
    uploader_id = Column(BigInteger, ForeignKey("sys_user.user_id"))
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    __table_args__ = (
        # 索引名必须数据库全局唯一：原先与 QuestionImportRecord 的索引同名
        # （均为 idx_import_status），SQLite 建表时第二张表即抛
        # "index idx_import_status already exists"，导致 52 个测试 error，
        # 且 migrate_study_materials.py 的 IF NOT EXISTS 静默跳过。
        Index("idx_material_parse_status", parse_status),
    )


class MaterialFile(Base):
    """资料原件留档（B1，2026-11-07）。

    为什么要这张表：导入 `.vtj` 向导时源文件（docx/pdf/xlsx）在解析完成后被删掉，
    库里有正文却没有原件——管理员想核对"当初传的是哪一版"只能靠记忆；试卷原卷更是必须留档。

    存储口径（用户 2026-11-07 裁定 A/A/A）：
    · **位置** = `<SQLITE_PATH 同级>/material_files/`（默认 `backend/data/material_files`），
      **不在 `/uploads` 静态目录下** → 只能走鉴权下载接口，匿名拿不到 URL；
    · **权限** = 管理员不限；非管理员只能下**已上架**（`study_material.status=1`）资料的原件；
    · **内容寻址** = 物理文件按 `sha256` 命名（`<前2位>/<sha256>.<ext>`），同一份文件只存一份，
      多条资料可引用同一物理文件；**删除资料只删本表行，物理文件留待清理脚本**（不靠引用计数误删）。

    与 `material_import_record` 的关系：那张表记"导入过程"，本表记"最终留档的原件"，
    一条资料可有多个文件（B2 的双格式配对：docx 主文件 + pdf 附件）。
    """
    __tablename__ = "material_file"

    file_id = Column(Integer, primary_key=True, autoincrement=True)
    material_id = Column(Integer, ForeignKey("study_material.material_id"),
                         nullable=False, comment="归属资料")
    # primary=主文件（导入的那个 docx/xlsx/pdf）/ attachment=附件（双格式配对的另一份）
    role = Column(String(20), default="primary", comment="primary / attachment")
    file_name = Column(String(255), comment="原始文件名（含扩展名，下载时用）")
    file_ext = Column(String(10), comment="小写扩展名，不含点")
    mime_type = Column(String(100), comment="下载 Content-Type")
    file_size = Column(BigInteger, comment="字节")
    sha256 = Column(String(64), comment="内容哈希，物理文件按它命名")
    storage_path = Column(String(500), comment="相对 material_files 根目录的路径，禁止绝对路径")
    source = Column(String(20), default="import", comment="import / upload（B2 批量）/ manual")
    uploader_id = Column(BigInteger, ForeignKey("sys_user.user_id"))
    create_time = Column(DateTime, default=datetime.now)

    __table_args__ = (
        Index("idx_material_file_material", material_id),
        Index("idx_material_file_sha", sha256),
        # 同一条资料同角色同一份内容只登记一次（重复导入时不再插第二行）
        Index("uq_material_file_material_sha_role", material_id, sha256, role,
              unique=True),
    )


class PaperParseDraft(Base):
    """试卷解析草稿（P3，2026-11-09）：上传的 docx/pdf 拆出来的"待确认题目"。

    为什么要有这一层（用户决策 ④）：自动拆题在 2024 国考那套卷上验证过，但**不同来源排版差异极大**，
    自动直入一旦错位，学生做到的就是错题。所以解析结果先落"草稿"，
    管理员在管理端逐题看一眼（可改题号/题型、删误拆），点「确认入库」才写 `question_bank`。

    生命周期：
      pending（刚解析完，等确认）→ confirmed（已入库，保留记录便于追溯）
                                  → discarded（人工放弃）
                                  → failed（解析失败，`message` 写原因，可重试）

    保留期（决策 S3）：`expires_at` = 解析后 30 天；到期由 `paper_ingest.cleanup_expired`
    只清 **pending/discarded** 的 `items_json` 与草稿图片目录，`confirmed` 只留摘要。

    `items_json` 结构（列表，每题一项）：:

        {"no": 12, "type": "单选", "stem": "……", "options": {"A": "…", "B": "…"},
         "shared": "情境材料(可空)", "section": 1,
         "images": [{"name": "p3_12_1.png", "width": 640, "height": 320}],
         "flags": ["选项不全", "依赖图"]}

    图片在解析时就写到 `images_dir`（草稿私有目录），确认入库时才复制到
    `app/static/questions/{qid}/` —— 这样"放弃"不会在正式图片目录里留垃圾。
    """
    __tablename__ = "paper_parse_draft"

    draft_id = Column(Integer, primary_key=True, autoincrement=True)
    material_id = Column(Integer, ForeignKey("study_material.material_id"),
                         nullable=False, comment="来源资料")
    paper_id = Column(Integer, comment="确认入库后挂到哪张卷（解析时按 paper_code 解析，可空）")
    status = Column(String(16), default="pending", nullable=False,
                    comment="pending / confirmed / discarded / failed")
    source_ext = Column(String(10), comment="docx / pdf")
    item_count = Column(Integer, default=0, comment="拆出多少题")
    items_json = Column(Text, comment="题目草稿（JSON 数组，见类文档）")
    warnings_json = Column(Text, comment="整卷级告警（缺号/选项不全比例等）")
    message = Column(String(500), comment="失败原因 / 确认结果摘要")
    images_dir = Column(String(500), comment="草稿图片目录（相对 storage 根），确认后不再使用")
    created_by = Column(BigInteger, ForeignKey("sys_user.user_id"))
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)
    expires_at = Column(DateTime, comment="保留到什么时候（S3：解析后 30 天）")

    __table_args__ = (
        Index("idx_paper_parse_draft_material", material_id),
        Index("idx_paper_parse_draft_status", status),
    )


class PaperAnswerDraft(Base):
    """答案解析草稿（P4，2026-11-09）。

    背景：现有答案素材**全是 PDF**（`题库/答案解析（不用打印）/` 47 份）。实测 4 套卷的答案
    PDF 能做到题号 397/397、答案自动识别 397/397，但不同来源写法差别很大，所以和"导题"一样
    走**草稿 → 预览 → 确认写入**：错一个答案，学生就对不上解析。

    与 `paper_parse_draft` 的分工：那张表管"题目从哪来"，本表管"答案/解析从哪来"。

    `items_json` 每题一项：:

        {"no": 12, "answer": "AB", "tier": "L1", "suggestion": "",
         "analysis": "本题考查…故正确答案为AB。", "flags": ["题型冲突"],
         "question_type": "多选", "current": ""}

    - `tier`：答案从哪一层读出来的（L0 直给 / L1 标记 / L2 结论 / L3 推断）；
    - `suggestion`：**只给建议不自动填**的那一层（L3 推断）的结果 —— 实测该层会错，必须人看一眼；
    - `current`：库里已有的答案（用于"默认保留 + 冲突标红"）。
    """
    __tablename__ = "paper_answer_draft"

    draft_id = Column(Integer, primary_key=True, autoincrement=True)
    paper_id = Column(Integer, nullable=False, comment="目标卷")
    status = Column(String(16), default="pending", nullable=False,
                    comment="pending / applied / discarded / failed")
    source_ext = Column(String(10), comment="pdf / docx / xlsx / txt")
    source_name = Column(String(255), comment="原始文件名（追溯用）")
    item_count = Column(Integer, default=0, comment="解析出多少题")
    conflict_count = Column(Integer, default=0, comment="与题型或已有答案冲突的题数")
    empty_count = Column(Integer, default=0, comment="没有解析出答案的题数")
    items_json = Column(Text, comment="答案草稿（JSON 数组，见类文档）")
    message = Column(String(500), comment="失败原因 / 写入结果摘要")
    created_by = Column(BigInteger, ForeignKey("sys_user.user_id"))
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)
    expires_at = Column(DateTime, comment="保留到什么时候（30 天）")

    __table_args__ = (
        Index("idx_paper_answer_draft_paper", paper_id),
        Index("idx_paper_answer_draft_status", status),
    )


# ------------------------------
# 新闻资讯模型（新增）
# ------------------------------

class NewsArticle(Base):
    """新闻资讯表"""
    __tablename__ = "news_article"
    
    news_id = Column(Integer, primary_key=True, autoincrement=True, comment="新闻ID")
    title = Column(String(500), nullable=False, comment="新闻标题")
    url = Column(String(1000), nullable=False, comment="原始链接")
    source = Column(String(50), nullable=False, comment="来源: cpd/people")
    category = Column(String(50), comment="分类: 理论/党史/公安报")
    category_code = Column(String(50), index=True, comment="分类字典 code")
    business_category = Column(String(50), index=True, comment="新闻2.0业务分类")
    region = Column(String(50), index=True, comment="新闻2.0地域展示名")
    region_level = Column(String(20), index=True, comment="地域层级: national/province/city")
    read_count = Column(Integer, default=0, comment="新闻累计阅读次数")
    content_hash = Column(String(64), index=True, comment="正文归一化哈希")
    review_status = Column(String(20), default="published", index=True, comment="draft/pending/published/rejected/archived")
    event_date = Column(Date, index=True, comment="事件日期")
    region_code = Column(String(20), index=True, comment="地域 code")
    source_id = Column(BigInteger, ForeignKey("content_source.source_id"), nullable=True, comment="统一来源ID")
    deleted_at = Column(DateTime, comment="软删除时间")
    ai_summary = Column(Text, comment="AI 摘要")
    ai_exam_points = Column(Text, comment="申论考点 JSON")
    ai_entities = Column(Text, comment="实体 JSON")
    ai_risk_flags = Column(Text, comment="合规风险 JSON")
    ai_status = Column(String(20), default="pending", comment="pending/ok/fallback/high_risk")
    ai_confidence = Column(Float, comment="AI 置信度")
    ai_run_at = Column(DateTime, comment="AI 处理时间")
    summary_status = Column(
        String(20),
        default="pending",
        index=True,
        comment="摘要生成状态 pending/processing/completed/failed",
    )
    summary_error = Column(Text, comment="摘要生成失败原因（脱敏）")
    summary_updated_at = Column(DateTime, comment="摘要状态最后更新时间")
    publish_date = Column(DateTime, comment="发布日期")
    summary = Column(Text, comment="摘要")
    content = Column(Text, comment="文章正文")
    status = Column(Integer, default=1, comment="状态")
    create_time = Column(DateTime, default=datetime.now, comment="入库时间")
    
    __table_args__ = (
        UniqueConstraint("title", "source", name="uq_news_title_source"),
        Index("idx_source_news", source),
        Index("idx_publish_date_news", publish_date),
    )

class NewsCategory(Base):
    """新闻分类字典（R2）"""
    __tablename__ = "news_category"

    category_code = Column(String(50), primary_key=True)
    name = Column(String(50), nullable=False, unique=True)
    sort = Column(Integer, default=0)
    enabled = Column(Integer, default=1)
    created_at = Column(DateTime, default=datetime.now)


class NewsSource(Base):
    """新闻来源注册表（R2）"""
    __tablename__ = "news_source"

    source_code = Column(String(50), primary_key=True)
    name = Column(String(100), nullable=False)
    base_url = Column(String(500), default="")
    adapter = Column(String(20), default="http", comment="http/playwright")
    cron = Column(String(50), default="0 8,18 * * *")
    trust_level = Column(Integer, default=50)
    enabled = Column(Integer, default=1)
    robots_note = Column(String(500), default="")
    last_cursor = Column(String(200), default="")
    last_success_at = Column(DateTime)
    created_at = Column(DateTime, default=datetime.now)


class NewsReview(Base):
    """新闻审核流水（R2.3）"""
    __tablename__ = "news_review"

    review_id = Column(Integer, primary_key=True, autoincrement=True)
    news_id = Column(BigInteger, ForeignKey("news_article.news_id"), nullable=False)
    action = Column(String(20), nullable=False)
    from_status = Column(String(20), default="")
    to_status = Column(String(20), default="")
    reviewer_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=True)
    reason = Column(Text)
    created_at = Column(DateTime, default=datetime.now)

    __table_args__ = (
        Index("idx_news_review_news", news_id, created_at),
        Index("idx_news_review_status", to_status, created_at),
    )


class NewsRead(Base):
    """新闻阅读记录表（P2-32）

    按 (user_id, news_id) 唯一。同一用户同一篇新闻只留一条，
    是 ``news.read``（E7）事件「同篇不重复发」的持久化依据，
    同时为前端提供后端权威的已读状态（不落 localStorage）。
    """
    __tablename__ = "news_read"

    read_id = Column(Integer, primary_key=True, autoincrement=True, comment="阅读记录ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    news_id = Column(BigInteger, ForeignKey("news_article.news_id"), nullable=False, comment="新闻ID")
    reading_seconds = Column(Integer, default=0, nullable=False, comment="累计阅读时长（秒），由前端上报累加")
    create_time = Column(DateTime, default=datetime.now, comment="首次阅读时间")

    user = relationship("SysUser")
    news = relationship("NewsArticle")

    __table_args__ = (
        UniqueConstraint("user_id", "news_id", name="uq_news_read_user_news"),
        Index("idx_user_id_newsread", user_id),
        Index("idx_news_id_newsread", news_id),
    )


# ------------------------------
# 收藏/笔记/标记模型（新增）
# ------------------------------

class FavoriteQuestion(Base):
    """题目收藏表"""
    __tablename__ = "favorite_question"

    fav_id = Column(Integer, primary_key=True, autoincrement=True, comment="收藏ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    question_id = Column(BigInteger, ForeignKey("question_bank.question_id"), nullable=False, comment="题目ID")
    reading_seconds = Column(Integer, default=0, nullable=False, comment="累计作答时长（秒），收藏卡展示")
    note_count = Column(Integer, default=0, nullable=False, comment="该题笔记数，收藏卡展示")
    create_time = Column(DateTime, default=datetime.now, comment="收藏时间")

    user = relationship("SysUser")
    question = relationship("QuestionBank")

    __table_args__ = (
        UniqueConstraint("user_id", "question_id", name="uq_user_question_fav"),
        Index("idx_user_id_fav", user_id),
        Index("idx_question_id_fav", question_id),
    )


class QuestionNote(Base):
    """题目笔记表"""
    __tablename__ = "question_note"

    note_id = Column(Integer, primary_key=True, autoincrement=True, comment="笔记ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    question_id = Column(BigInteger, ForeignKey("question_bank.question_id"), nullable=False, comment="题目ID")
    note_text = Column(Text, nullable=False, comment="笔记内容")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")

    user = relationship("SysUser")
    question = relationship("QuestionBank")

    __table_args__ = (
        Index("idx_user_id_note", user_id),
        Index("idx_question_id_note", question_id),
    )


class QuestionMarker(Base):
    """题目标记表（重要/疑难/易错等）"""
    __tablename__ = "question_marker"

    marker_id = Column(Integer, primary_key=True, autoincrement=True, comment="标记ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    question_id = Column(BigInteger, ForeignKey("question_bank.question_id"), nullable=False, comment="题目ID")
    marker_type = Column(String(20), nullable=False, comment="标记类型: difficult/important/confusing/tricky")
    marker_label = Column(String(50), comment="标记标签（自定义）")
    create_time = Column(DateTime, default=datetime.now, comment="标记时间")

    user = relationship("SysUser")
    question = relationship("QuestionBank")

    __table_args__ = (
        UniqueConstraint("user_id", "question_id", name="uq_user_question_marker"),
        Index("idx_user_id_marker", user_id),
        Index("idx_question_id_marker", question_id),
    )

# ============================================================
# 三端分离架构新增模型
# ============================================================

class School(Base):
    """学校/机构表 — 支持多校区管理"""
    __tablename__ = "school"

    school_id = Column(Integer, primary_key=True, autoincrement=True, comment="学校ID")
    school_name = Column(String(100), nullable=False, comment="学校名称")
    school_code = Column(String(50), unique=True, comment="学校代码")
    region = Column(String(100), comment="所在地区")
    contact = Column(String(50), comment="联系人电话")
    address = Column(String(200), comment="详细地址")
    status = Column(Integer, default=1, comment="状态 1正常/0禁用")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")

    __table_args__ = (
        Index("idx_school_code", school_code),
        Index("idx_school_region", region),
        Index("idx_school_status", status),
    )


class SysAnnouncement(Base):
    """系统公告表 — 管理员发布、三端可见"""
    __tablename__ = "sys_announcement"

    announcement_id = Column(Integer, primary_key=True, autoincrement=True, comment="公告ID")
    title = Column(String(200), nullable=False, comment="公告标题")
    content = Column(Text, nullable=False, comment="公告内容(支持HTML)")
    level = Column(Enum("info", "warning", "urgent"), default="info", comment="公告级别")
    target_role = Column(String(100), default="all", comment="目标角色: all/student/teacher/admin, 逗号分隔")
    publisher_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="发布人ID")
    is_pinned = Column(Integer, default=0, comment="是否置顶")
    view_count = Column(Integer, default=0, comment="浏览次数")
    publish_time = Column(DateTime, default=datetime.now, comment="发布时间")
    expire_time = Column(DateTime, comment="过期时间(空=永不过期)")
    status = Column(Integer, default=1, comment="状态 1正常/0删除")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")

    publisher = relationship("SysUser")

    __table_args__ = (
        Index("idx_publish_time", publish_time),
        Index("idx_target_role", target_role),
        Index("idx_level_sysannouncement", level),
        Index("idx_status_sysannouncement", status),
    )


class SysBackupRecord(Base):
    """数据备份记录表 — 管理员端数据备份与恢复"""
    __tablename__ = "sys_backup_record"

    backup_id = Column(Integer, primary_key=True, autoincrement=True, comment="备份ID")
    backup_type = Column(Enum("full", "incremental"), default="full", comment="备份类型")
    backup_name = Column(String(200), comment="备份名称")
    file_path = Column(String(500), nullable=False, comment="备份文件路径")
    file_size = Column(BigInteger, default=0, comment="文件大小(字节)")
    table_count = Column(Integer, default=0, comment="备份表数量")
    record_count = Column(Integer, default=0, comment="备份记录数")
    status = Column(Enum("running", "completed", "failed"), default="running", comment="备份状态")
    error_message = Column(Text, comment="错误信息")
    operator_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="操作人ID")
    start_time = Column(DateTime, default=datetime.now, comment="开始时间")
    end_time = Column(DateTime, comment="完成时间")

    operator = relationship("SysUser")

    __table_args__ = (
        Index("idx_backup_status", status),
        Index("idx_backup_start_time", start_time),
        Index("idx_backup_type", backup_type),
    )


class SysVersion(Base):
    """系统版本管理表 — 版本更新与功能开发"""
    __tablename__ = "sys_version"

    version_id = Column(Integer, primary_key=True, autoincrement=True, comment="版本ID")
    version_code = Column(String(20), unique=True, nullable=False, comment="版本号 如 2.1.0")
    version_name = Column(String(100), comment="版本名称")
    release_notes = Column(Text, comment="更新日志(支持Markdown)")
    download_url = Column(String(500), comment="下载地址")
    file_size = Column(BigInteger, comment="安装包大小(字节)")
    force_update = Column(Integer, default=0, comment="是否强制更新 0否/1是")
    platform = Column(String(50), default="all", comment="平台: web/ios/android/all")
    publish_time = Column(DateTime, default=datetime.now, comment="发布时间")
    publisher_id = Column(BigInteger, ForeignKey("sys_user.user_id"), comment="发布人ID")
    status = Column(Integer, default=1, comment="状态 1正常/0废弃")

    publisher = relationship("SysUser")

    __table_args__ = (
        Index("idx_version_code", version_code),
        Index("idx_publish_time_sysversion", publish_time),
        Index("idx_platform", platform),
    )


class SysDictType(Base):
    """数据字典类型表"""
    __tablename__ = "sys_dict_type"

    dict_type_id = Column(Integer, primary_key=True, autoincrement=True, comment="字典类型ID")
    dict_name = Column(String(100), nullable=False, comment="字典名称")
    dict_code = Column(String(50), unique=True, nullable=False, comment="字典编码")
    description = Column(String(200), comment="字典描述")
    status = Column(Integer, default=1, comment="状态")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")

    __table_args__ = (
        Index("idx_dict_code", dict_code),
    )


class SysDictData(Base):
    """数据字典数据表"""
    __tablename__ = "sys_dict_data"

    dict_data_id = Column(Integer, primary_key=True, autoincrement=True, comment="字典数据ID")
    dict_type_id = Column(Integer, ForeignKey("sys_dict_type.dict_type_id"), nullable=False, comment="字典类型ID")
    label = Column(String(100), nullable=False, comment="字典标签(显示)")
    value = Column(String(100), nullable=False, comment="字典值(存储)")
    css_class = Column(String(50), comment="样式类名(如标签颜色)")
    sort_order = Column(Integer, default=1, comment="排序")
    is_default = Column(Integer, default=0, comment="是否默认值")
    status = Column(Integer, default=1, comment="状态")
    remark = Column(String(200), comment="备注")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")

    dict_type = relationship("SysDictType")

    __table_args__ = (
        UniqueConstraint("dict_type_id", "value", name="uk_dict_type_value"),
        Index("idx_dict_type_id", dict_type_id),
        Index("idx_dict_sort_order", sort_order),
    )


class PaperApprovalWorkflow(Base):
    """试卷审批工作流表 — 增强版，支持多级审批"""
    __tablename__ = "paper_approval_workflow"

    workflow_id = Column(Integer, primary_key=True, autoincrement=True, comment="工作流ID")
    paper_id = Column(BigInteger, ForeignKey("exam_paper.paper_id"), nullable=False, comment="试卷ID")
    submitter_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="提交人ID(教师)")
    approver_id = Column(BigInteger, ForeignKey("sys_user.user_id"), comment="审批人ID(教研组长/管理员)")
    step = Column(Integer, default=1, comment="审批步骤 1初审/2复审")
    status = Column(Enum("pending", "approved", "rejected"), default="pending", comment="审批状态")
    opinion = Column(Text, comment="审批意见")
    submit_time = Column(DateTime, default=datetime.now, comment="提交时间")
    approve_time = Column(DateTime, comment="审批时间")

    paper = relationship("ExamPaper")
    submitter = relationship("SysUser", foreign_keys=[submitter_id])
    approver = relationship("SysUser", foreign_keys=[approver_id])

    __table_args__ = (
        Index("idx_workflow_paper_id", paper_id),
        Index("idx_workflow_submitter", submitter_id),
        Index("idx_workflow_approver", approver_id),
        Index("idx_workflow_status", status),
    )


# ------------------------------
# 新闻增强模型（图片/收藏/笔记）
# ------------------------------

class NewsImage(Base):
    """新闻图片关联表"""
    __tablename__ = "news_image"
    image_id = Column(Integer, primary_key=True, autoincrement=True)
    news_id = Column(BigInteger, ForeignKey("news_article.news_id"), nullable=False)
    image_path = Column(String(500), nullable=False)
    image_order = Column(Integer, default=0)
    media_asset_id = Column(String(32), ForeignKey("media_assets.asset_id"), nullable=True, index=True)
    create_time = Column(DateTime, default=datetime.now)
    news = relationship("NewsArticle")
    __table_args__ = (Index("idx_news_id_newsimage", news_id),)


class NewsFavorite(Base):
    """新闻收藏表"""
    __tablename__ = "news_favorite"
    fav_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False)
    news_id = Column(BigInteger, ForeignKey("news_article.news_id"), nullable=False)
    reading_seconds = Column(Integer, default=0, nullable=False, comment="累计阅读时长（秒），与 news_read 同步")
    note_count = Column(Integer, default=0, nullable=False, comment="该新闻笔记数，收藏卡展示")
    create_time = Column(DateTime, default=datetime.now)
    user = relationship("SysUser")
    news = relationship("NewsArticle")
    __table_args__ = (
        UniqueConstraint("user_id", "news_id", name="uq_user_news_fav"),
        Index("idx_user_id_newsfav", user_id),
        Index("idx_news_id_newsfav", news_id),
    )


# ------------------------------
# 快速练习模块 — 子科目 & 题目-考点关联
# ------------------------------

class SubCategory(Base):
    """子科目表 — 科目下的二级分类（如行测→政治理论）"""
    __tablename__ = "sub_categories"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="子科目ID")
    subject_id = Column(Integer, ForeignKey("question_subject.subject_id"), nullable=False, comment="所属科目ID")
    name = Column(String(100), nullable=False, comment="子科目名称")
    description = Column(String(500), comment="子科目描述")
    sort_order = Column(Integer, default=1, comment="排序序号")
    status = Column(Integer, default=1, comment="状态 1正常/0禁用")

    subject = relationship("QuestionSubject")

    __table_args__ = (
        UniqueConstraint("subject_id", "name", name="uq_subject_subcategory_name"),
        Index("idx_sub_category_subject", subject_id),
        Index("idx_sub_category_sort", sort_order),
    )


class QuestionKnowledge(Base):
    """题目-考点关联表 — 多对多关系"""
    __tablename__ = "question_knowledge"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="关联ID")
    question_id = Column(BigInteger, ForeignKey("question_bank.question_id"), nullable=False, comment="题目ID")
    knowledge_point_id = Column(BigInteger, ForeignKey("knowledge_point.point_id"), nullable=False, comment="考点ID")

    question = relationship("QuestionBank")
    knowledge_point = relationship("KnowledgePoint")

    __table_args__ = (
        UniqueConstraint("question_id", "knowledge_point_id", name="uq_question_knowledge"),
        Index("idx_qk_question", question_id),
        Index("idx_qk_knowledge", knowledge_point_id),
    )


class NewsNote(Base):
    """新闻笔记表（划线+想法）"""
    __tablename__ = "news_note"
    note_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False)
    news_id = Column(BigInteger, ForeignKey("news_article.news_id"), nullable=False)
    note_text = Column(Text, nullable=False, comment="想法内容")
    quote_text = Column(Text, comment="划线原文")
    quote_position = Column(Integer, comment="位置锚点")
    color = Column(String(10), default="#FFD700", comment="划线颜色")
    line_style = Column(String(20), default='wavy', comment="划线样式: wavy/straight/marker")
    create_time = Column(DateTime, default=datetime.now)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now)
    user = relationship("SysUser")
    news = relationship("NewsArticle")
    __table_args__ = (
        Index("idx_user_id_newsnote", user_id),
        Index("idx_news_id_newsnote", news_id),
    )


class UserQuoteClip(Base):
    """用户从新闻中沉淀的个人金句。"""
    __tablename__ = "user_quote_clip"
    clip_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False)
    news_id = Column(BigInteger, ForeignKey("news_article.news_id"), nullable=False)
    quote_text = Column(Text, nullable=False, comment="选中原文")
    note = Column(Text, comment="用户备注")
    create_time = Column(DateTime, default=datetime.now)
    user = relationship("SysUser")
    news = relationship("NewsArticle")
    __table_args__ = (
        Index("idx_user_id_quote_clip", user_id),
        Index("idx_news_id_quote_clip", news_id),
    )


# ------------------------------
# 申论金句模块
# ------------------------------

class EssayQuote(Base):
    """申论金句表"""
    __tablename__ = "essay_quote"
    quote_id = Column(Integer, primary_key=True, autoincrement=True, comment="金句ID")
    content = Column(Text, nullable=False, comment="金句内容")
    source = Column(String(200), comment="来源")
    category = Column(String(50), comment="分类（8类唯一）: 公安专题/政治/法治/民生/文化/生态/经济/古典名言")
    author = Column(String(100), comment="作者")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    status = Column(Integer, default=1, comment="状态 1正常/0禁用")
    # 内容知识中枢 R0（v3.0 §6.2）
    quote_uid = Column(String(40), unique=True, index=True, comment="稳定ID")
    normalized_hash = Column(String(64), index=True, comment="归一化内容哈希")
    review_status = Column(String(20), nullable=False, default="published", index=True, comment="审核状态")
    source_id = Column(Integer, ForeignKey("content_source.source_id"), nullable=True, comment="主来源")
    quality_score = Column(Float, comment="质量分 0-100")
    translation = Column(Text, comment="白话文翻译")
    explanation = Column(Text, comment="核心释义")
    exam_points = Column(Text, comment="申论考点 JSON 数组")
    deleted_at = Column(DateTime, comment="软删除时间")

    __table_args__ = (
        Index("idx_category_essayquote", category),
        Index("idx_status_essayquote", status),
    )


class QuoteFavorite(Base):
    """金句收藏表"""
    __tablename__ = "quote_favorite"
    fav_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False)
    quote_id = Column(Integer, ForeignKey("essay_quote.quote_id"), nullable=True)
    obsidian_source = Column(String(200), nullable=True, comment="Obsidian 金句来源标识（文件名）")
    create_time = Column(DateTime, default=datetime.now)

    user = relationship("SysUser")
    quote = relationship("EssayQuote")

    __table_args__ = (
        UniqueConstraint("user_id", "quote_id", name="uq_user_quote_fav"),
        UniqueConstraint("user_id", "obsidian_source", name="uq_user_obsidian_fav"),
        Index("idx_user_id_quotefavorite", user_id),
    )


# ------------------------------
# 操作审计日志模型 (新增)
# ------------------------------

class OperationLog(Base):
    """试卷/题目操作审计日志表"""
    __tablename__ = "operation_logs"
    
    log_id = Column(Integer, primary_key=True, autoincrement=True, comment="日志ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="操作人ID")
    action = Column(String(50), nullable=False, comment="操作类型: delete_paper/update_paper/confirm_paper/batch_update_type/batch_add_explanation")
    target_type = Column(String(50), nullable=False, comment="目标类型: paper/question")
    target_id = Column(BigInteger, comment="目标ID")
    details = Column(Text, comment="操作详情(JSON)")
    ip_address = Column(String(45), comment="IP地址")
    user_agent = Column(String(500), comment="用户代理")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")
    
    user = relationship("SysUser")
    
    __table_args__ = (
        Index("idx_user_action_time", "user_id", "action", "created_at"),
        Index("idx_target", "target_type", "target_id"),
    )


class MaterialClassificationRule(Base):
    """资料分类规则表"""
    __tablename__ = "material_classification_rules"
    
    rule_id = Column(Integer, primary_key=True, autoincrement=True)
    rule_name = Column(String(100), nullable=False, comment="规则名称")
    rule_type = Column(String(50), nullable=False, comment="format/content/keyword")
    rule_config = Column(JSON, comment="规则配置")
    priority = Column(Integer, default=0, comment="优先级")
    enabled = Column(Boolean, default=True, comment="是否启用")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")


class MaterialDuplicateRecord(Base):
    """资料去重记录表"""
    __tablename__ = "material_duplicate_records"
    
    record_id = Column(Integer, primary_key=True, autoincrement=True)
    original_material_id = Column(Integer, ForeignKey("study_material.material_id"), comment="原始资料ID")
    duplicate_material_id = Column(Integer, ForeignKey("study_material.material_id"), comment="重复资料ID")
    similarity = Column(DECIMAL(5, 4), comment="相似度")
    duplicate_type = Column(String(20), comment="exact/fingerprint/semantic")
    status = Column(String(20), default="pending", comment="pending/confirmed/ignored")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")


# ------------------------------
# 学生端「我的」模块模型（成就/反馈）
# ------------------------------

class Achievement(Base):
    """成就目录表"""
    __tablename__ = "achievement"

    achievement_id = Column(Integer, primary_key=True, autoincrement=True, comment="成就ID")
    category = Column(String(32), nullable=False, comment="分类: 坚持/数量/正确率/错题/社交/综合/联考特色/隐藏/赛季限定")
    name = Column(String(50), nullable=False, comment="成就名称")
    icon = Column(String(16), default="", comment="图标(emoji)")
    condition_desc = Column(String(200), nullable=False, comment="获得条件描述")
    reward_coins = Column(Integer, default=0, comment="奖励金币")
    trigger_type = Column(String(32), nullable=False, comment="触发类型")
    condition_code = Column(String(32), nullable=False, comment="判定条件码")
    threshold = Column(Integer, default=0, comment="条件阈值")
    extra = Column(String(32), comment="附加参数")
    sort_order = Column(Integer, default=0, comment="排序")
    is_hidden = Column(Integer, default=0, comment="是否隐藏成就: 1=条件对学生隐藏(仅剪影)")
    style_params = Column(JSON, comment="徽章视觉参数JSON(shape/material/palette/icon等)")
    tier_times = Column(JSON, comment="五档升级阈值倍数数组如[1,2,4,8,16]; NULL=不升档")
    badge_tier = Column(String(20), comment="固定成色(黑铁/青铜/白银/黄金/钻石)，按获取难度定，不随玩家基数变")

    __table_args__ = (
        Index("idx_achievement_category", category),
        Index("idx_achievement_trigger", trigger_type),
    )


class BadgePack(Base):
    """徽章包（P3B）：一套可发布/回滚的徽章图片与元数据。

    为什么单独建表而不改 Achievement：
        Achievement 是成就目录（业务规则），徽章包是视觉资产（可整体换版）。
        一个成就码可以换图，但成就是否获得、阈值、奖励不能跟着图片版本变。
    """
    __tablename__ = "badge_pack"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键")
    pack_id = Column(String(64), nullable=False, index=True, comment="包 ID")
    version = Column(String(20), nullable=False, comment="包版本 semver")
    name = Column(String(80), nullable=False, comment="包名称")
    owner = Column(String(80), nullable=False, comment="维护人")
    description = Column(String(500), comment="说明")
    manifest = Column(JSON, nullable=False, comment="完整 pack.json")
    sha256 = Column(String(64), nullable=False, comment="pack.json 的 sha256")
    status = Column(String(16), default="published", comment="draft/published/revoked")
    created_by = Column(BigInteger, ForeignKey("sys_user.user_id"), comment="导入管理员")
    created_at = Column(DateTime, default=datetime.now, comment="导入时间")
    published_at = Column(DateTime, default=datetime.now, comment="发布时间")

    __table_args__ = (
        UniqueConstraint("pack_id", "version", name="uk_badge_pack_version"),
        Index("idx_badge_pack_status", status),
    )



class UserAchievement(Base):
    """用户成就表（幂等核心：唯一约束）"""
    __tablename__ = "user_achievement"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="记录ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    achievement_id = Column(Integer, ForeignKey("achievement.achievement_id"), nullable=False, comment="成就ID")
    obtained_at = Column(DateTime, default=datetime.now, comment="获得时间")
    tier = Column(Integer, default=1, comment="徽章档位: 1铜/2银/3金/4铂金/5钻石")
    tier_snapshot = Column(Integer, comment="获得时的档位索引 0-4（与 badge_service.TIERS 对齐）")
    snapshot_estimated = Column(Integer, default=0,
                                comment="1=档位快照为回填估算（2026-10-30 前获得的历史数据）")

    user = relationship("SysUser")

    __table_args__ = (
        UniqueConstraint("user_id", "achievement_id", name="uk_user_achievement"),
        Index("idx_user_achievement_user", user_id),
    )


class BadgeNameBank(Base):
    """徽章名称库表（规则引擎/LLM 产出统一入库）"""
    __tablename__ = "badge_name_bank"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="名称ID")
    name = Column(String(50), nullable=False, comment="徽章名称(2-6字)")
    category = Column(String(32), comment="适用类别")
    prefix_word = Column(String(20), comment="前缀词")
    body_word = Column(String(30), comment="主体词")
    suffix_word = Column(String(10), comment="后缀词")
    score = Column(DECIMAL(8, 2), default=0, comment="音韵/契合度评分")
    source = Column(String(16), default="rule", comment="来源: rule/llm/manual")
    used = Column(Integer, default=0, comment="是否已被占用")
    style_seed = Column(String(32), comment="生成种子(可复现)")
    created_at = Column(DateTime, default=datetime.now, comment="入库时间")

    __table_args__ = (
        Index("idx_badge_name_name", name),
        Index("idx_badge_name_cat", category),
    )


class Task(Base):
    """任务目录表（每日/周常/赛季）"""
    __tablename__ = "badge_task"

    task_id = Column(Integer, primary_key=True, autoincrement=True, comment="任务ID")
    task_code = Column(String(50), unique=True, nullable=False, comment="任务代码")
    t_type = Column(String(16), nullable=False, comment="周期: daily/weekly/season")
    title = Column(String(100), nullable=False, comment="任务名称")
    description = Column(String(300), comment="任务描述")
    metric = Column(String(32), nullable=False, comment="进度指标码(calc)/事件码(event)")
    mode = Column(String(16), default="calc", comment="进度模式: calc=重算/event=事件累计")
    threshold = Column(Integer, default=1, comment="目标值")
    reward_coins = Column(Integer, default=0, comment="奖励金币")
    reward_growth = Column(Integer, default=0, comment="奖励成长值")
    sort_order = Column(Integer, default=0, comment="排序")
    enabled = Column(Integer, default=1, comment="是否启用")
    # ===== M2 周任务（2026-11-05）=====
    difficulty_factor = Column(DECIMAL(4, 2), default=1.0, comment="难度系数 1.0/1.2/1.4/1.6")
    scarcity_factor = Column(DECIMAL(4, 2), default=1.0, comment="稀缺系数 1.30 置顶 / 1.15 限时")
    category = Column(String(8), default="A", comment="任务类型: A 定量 / B 连续 / C 场景")
    coupon_code = Column(String(64), nullable=True, comment="完成时额外发放的券（C 类场景）")
    pin_eligible = Column(Integer, default=0, comment="是否可被选入置顶槽位(0/1)")
    metric_param = Column(Integer, nullable=True, comment="指标参数（如知识点ID，用于个性化任务）")
    personalized_for = Column(BigInteger, nullable=True, comment="个性化任务所属用户（空=全站任务）")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")

    __table_args__ = (
        Index("idx_badge_task_type", t_type),
    )


class WeeklyTaskPool(Base):
    """周任务置顶池（2026-11-05 M2）。

    置顶是稀缺资源：每周全站只置顶 2–3 个任务（设计文档 §3.4）。
    每周一 00:05 由调度重建本周池（week_key + 槽位），用户侧按 `pinned_slot` 排序展示，
    并套用 `scarcity_factor`（1.30/1.45/1.50）提高奖励。
    """

    __tablename__ = "weekly_task_pool"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="池记录ID")
    week_key = Column(String(20), nullable=False, comment="ISO 周键，如 2026-W45")
    task_id = Column(Integer, ForeignKey("badge_task.task_id"), nullable=False, comment="任务ID")
    pinned_slot = Column(Integer, default=0, comment="置顶槽位 1..3，0=普通")
    audience = Column(String(16), default="all", comment="受众: all/student/teacher")
    source = Column(String(8), default="auto", comment="来源: auto 自动排期 / manual 管理员指定")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")

    __table_args__ = (
        UniqueConstraint("week_key", "task_id", name="uk_weekly_pool_task"),
        Index("idx_weekly_pool_week", week_key),
    )


class KgUserNodeState(Base):
    """用户级知识节点状态（2026-11-05 M3 自生长知识库）。

    为什么新建而不是复用 knowledge_point：
    - `knowledge_point` 是题目/教材的静态结构，全站共用；
    - 自生长需要**每个用户**自己的掌握度与生长热度（同一知识点，A 掌握 B 没掌握）。

    掌握度 mastery ∈ [0,1]（EMA 更新）；生长热度 heat ≥0（随时间衰减，被行为事件加热）。
    """

    __tablename__ = "kg_user_node_state"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    point_id = Column(Integer, ForeignKey("knowledge_point.point_id"), nullable=False, comment="知识点ID")
    mastery = Column(Float, default=0.0, comment="掌握度 0~1")
    heat = Column(Float, default=0.0, comment="生长热度（越大越'正在生长'）")
    attempt_count = Column(Integer, default=0, comment="答题次数")
    correct_count = Column(Integer, default=0, comment="答对次数")
    last_event_at = Column(DateTime, nullable=True, comment="最近一次行为时间")
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    __table_args__ = (
        UniqueConstraint("user_id", "point_id", name="uk_kg_user_node"),
        Index("idx_kg_user_node_user", user_id),
    )


class KgNodeLayout(Base):
    """用户级图谱节点坐标（2026-11-15）。

    为什么落库而不是 localStorage：PC / 平板 / 手机各自一份 localStorage，
    换设备或清缓存布局就丢；写库后同一账号在任何设备都能回到自己的布局。

    - mode：mine（个人图谱）/ global（全局图谱），两张图节点集合不同，必须分开存；
    - x / y：svg 用户坐标（以质心为原点的力导向坐标系），与画布尺寸无关，故三端通用。
    """

    __tablename__ = "kg_node_layout"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    mode = Column(String(16), default="mine", nullable=False, comment="图谱模式 mine/global")
    point_id = Column(Integer, nullable=False, comment="知识点ID（不设外键：全局图谱节点可能被清理）")
    x = Column(Float, default=0.0, nullable=False, comment="节点 x 坐标")
    y = Column(Float, default=0.0, nullable=False, comment="节点 y 坐标")
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    __table_args__ = (
        UniqueConstraint("user_id", "mode", "point_id", name="uk_kg_node_layout"),
        Index("idx_kg_node_layout_user_mode", user_id, mode),
    )


class KgUserEdge(Base):
    """用户级知识边权重（自生长：边由用户行为动态新增/加权）。

    与静态 `kg_edge` 的区别：这里是"这个用户的图谱"，权重随其行为演化；
    错题与笔记在同一时间窗内命中两个节点时，二者之间的边被创建或加权。
    """

    __tablename__ = "kg_user_edge"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False)
    src_point = Column(Integer, nullable=False, comment="源知识点ID")
    dst_point = Column(Integer, nullable=False, comment="目标知识点ID")
    rel_type = Column(String(32), default="co_occur", comment="关系: co_occur/weakness_linked")
    weight = Column(Float, default=1.0, comment="边权重")
    heat = Column(Float, default=0.0, comment="边的生长热度")
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    __table_args__ = (
        UniqueConstraint("user_id", "src_point", "dst_point", "rel_type", name="uk_kg_user_edge"),
        Index("idx_kg_user_edge_user", user_id),
    )


class KgUserEvent(Base):
    """行为事件流水（答题/错题/笔记编辑），用于重放与生长曲线计算。"""

    __tablename__ = "kg_user_event"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False)
    point_id = Column(Integer, nullable=False, comment="知识点ID")
    event_type = Column(String(16), nullable=False, comment="answer_correct/answer_wrong/note_edit")
    weight = Column(Float, default=1.0, comment="事件权重（错题>编辑>普通）")
    ref_id = Column(Integer, nullable=True, comment="关联题目/记录ID")
    created_at = Column(DateTime, default=datetime.now)

    __table_args__ = (Index("idx_kg_event_user_time", user_id, created_at),)


class UserTaskProgress(Base):
    """用户任务进度表（按周期幂等）"""
    __tablename__ = "user_task_progress"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="记录ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    task_id = Column(Integer, ForeignKey("badge_task.task_id"), nullable=False, comment="任务ID")
    period_key = Column(String(20), nullable=False, comment="周期键: 如20260916/2026-W38/202609")
    current = Column(Integer, default=0, comment="当前进度")
    completed = Column(Integer, default=0, comment="是否已完成")
    claimed = Column(Integer, default=0, comment="是否已领取奖励")
    # ===== M2 周任务状态机（2026-11-05）=====
    pending_verify = Column(Integer, default=0, comment="待判定: 1=已达阈值待服务端二次校验")
    expired = Column(Integer, default=0, comment="已失效: 1=周期结束未达标或校验失败")
    revoked = Column(Integer, default=0, comment="已回滚: 1=风控回溯撤销")
    completed_at = Column(DateTime, comment="完成时间")
    claimed_at = Column(DateTime, comment="领取时间")
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")

    user = relationship("SysUser")

    __table_args__ = (
        UniqueConstraint("user_id", "task_id", "period_key", name="uk_user_task_period"),
        Index("idx_user_task_user", user_id),
    )


class Title(Base):
    """称号目录表"""
    __tablename__ = "badge_title"

    title_id = Column(Integer, primary_key=True, autoincrement=True, comment="称号ID")
    title_code = Column(String(50), unique=True, nullable=False, comment="称号代码")
    name = Column(String(50), nullable=False, comment="称号名称")
    description = Column(String(200), comment="称号描述")
    unlock_level = Column(Integer, nullable=False, comment="解锁所需学习等级")
    sort_order = Column(Integer, default=0, comment="排序")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")

    __table_args__ = (
        Index("idx_badge_title_level", unlock_level),
    )


class UserTitle(Base):
    """用户称号表（已解锁 + 佩戴状态）"""
    __tablename__ = "user_title"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="记录ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    title_id = Column(Integer, ForeignKey("badge_title.title_id"), nullable=False, comment="称号ID")
    obtained_at = Column(DateTime, default=datetime.now, comment="解锁时间")
    equipped = Column(Integer, default=0, comment="是否佩戴: 1=佩戴")

    user = relationship("SysUser")

    __table_args__ = (
        UniqueConstraint("user_id", "title_id", name="uk_user_title"),
        Index("idx_user_title_user", user_id),
    )

class UserFeedback(Base):
    """用户意见反馈表"""
    __tablename__ = "user_feedback"

    feedback_id = Column(Integer, primary_key=True, autoincrement=True, comment="反馈ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="提交人ID")
    category = Column(String(32), nullable=False, comment="分类: 功能异常/数据错误/界面问题/其他")
    content = Column(Text, nullable=False, comment="反馈内容")
    contact = Column(String(100), comment="联系方式(可选)")
    status = Column(String(20), default="pending", comment="状态: pending/claimed/replied/resolved/rejected/merged")
    reply = Column(Text, comment="管理员/教师回复（兼容旧字段）")
    reply_by = Column(BigInteger, comment="回复人ID")
    replied_at = Column(DateTime, comment="回复时间")
    created_at = Column(DateTime, default=datetime.now, comment="提交时间")
    # 2026-11-07：论坛/平板反馈支持匿名展示（user_id 仍保留用于治理）
    is_anonymous = Column(Integer, default=0, comment="是否匿名 0/1")

    # === 工单化扩展（P0） ===
    ticket_no = Column(String(24), unique=True, comment="工单号 FBYYYYMMDD-000001")
    feedback_type = Column(String(32), comment="类型: question_content/answer/analysis/function/other")
    question_id = Column(BigInteger, comment="关联题目ID")
    practice_record_id = Column(BigInteger, comment="关联练习记录ID")
    attachments = Column(JSON, comment="截图列表 JSON")
    priority = Column(String(10), default="normal", comment="优先级 low/normal/high")
    handler_id = Column(BigInteger, comment="处理人ID")
    claimed_at = Column(DateTime, comment="认领时间")
    first_response_at = Column(DateTime, comment="首次响应时间（SLA 24h）")
    resolved_at = Column(DateTime, comment="解决/驳回时间（SLA 72h）")
    source = Column(String(20), default="form", comment="来源 form/forum/practice")
    forum_post_id = Column(BigInteger, comment="来源论坛帖子ID")
    subject_id = Column(Integer, comment="科目ID（用于范围分配）")
    merged_into = Column(BigInteger, comment="合并到的主工单ID")

    user = relationship("SysUser")

    __table_args__ = (
        Index("idx_feedback_user", user_id),
        Index("idx_feedback_status", status),
        Index("idx_feedback_created", created_at),
        Index("idx_feedback_ticket", ticket_no),
        Index("idx_feedback_handler", handler_id),
        Index("idx_feedback_question", question_id),
    )


class FeedbackReply(Base):
    """反馈工单的多轮回复。"""
    __tablename__ = "feedback_reply"

    reply_id = Column(Integer, primary_key=True, autoincrement=True, comment="回复ID")
    feedback_id = Column(Integer, ForeignKey("user_feedback.feedback_id"), nullable=False, comment="工单ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="回复人ID")
    role = Column(String(20), comment="回复人角色 student/practice_admin/teacher/admin")
    content = Column(Text, nullable=False, comment="回复内容")
    attachments = Column(JSON, comment="附件 JSON")
    created_at = Column(DateTime, default=datetime.now, comment="回复时间")

    __table_args__ = (
        Index("idx_feedback_reply_feedback", feedback_id, created_at),
    )
class UserCapability(Base):
    """按用户授予的能力包（练习管理员等）。

    与角色权限分离：角色决定基础能力，能力包决定额外授权与范围。
    scope_type: global / subject / class；scope_id 对应科目或班级标识。
    """
    __tablename__ = "user_capability"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="被授权用户")
    capability_code = Column(String(32), nullable=False, comment="能力码: practice_admin_teacher/practice_admin_student")
    scope_type = Column(String(16), nullable=False, default="subject", comment="范围: global/subject/class")
    scope_id = Column(Integer, comment="科目ID（scope_type=subject 时使用）")
    scope_key = Column(String(64), comment="范围键（scope_type=class 时存班级名）")
    status = Column(String(16), nullable=False, default="active", comment="状态: active/revoked")
    granted_by = Column(BigInteger, comment="授权人ID")
    granted_at = Column(DateTime, default=datetime.now, comment="授权时间")
    revoked_at = Column(DateTime, comment="撤销时间")
    note = Column(String(255), comment="任命说明")

    user = relationship("SysUser", foreign_keys=[user_id])

    __table_args__ = (
        UniqueConstraint("user_id", "capability_code", "scope_type", "scope_id", name="uk_user_capability"),
        Index("idx_capability_user_status", user_id, status),
        Index("idx_capability_scope", capability_code, scope_type, scope_id),
    )


class ForumReport(Base):
    """论坛举报（帖子/评论/用户）。"""
    __tablename__ = "forum_report"

    report_id = Column(Integer, primary_key=True, autoincrement=True, comment="举报ID")
    reporter_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="举报人")
    target_type = Column(String(10), nullable=False, comment="目标类型: POST/COMMENT/USER")
    target_id = Column(BigInteger, nullable=False, comment="目标ID")
    reason_code = Column(String(20), nullable=False, comment="原因: spam/abuse/illegal/other")
    reason_text = Column(String(200), comment="补充说明")
    status = Column(String(16), nullable=False, default="PENDING", comment="PENDING/ACCEPTED/REJECTED")
    handled_by = Column(BigInteger, comment="处理人")
    handled_at = Column(DateTime, comment="处理时间")
    created_at = Column(DateTime, default=datetime.now, comment="举报时间")

    __table_args__ = (
        UniqueConstraint("reporter_id", "target_type", "target_id", name="uk_forum_report_once"),
        Index("idx_forum_report_status", status, created_at),
        Index("idx_forum_report_target", target_type, target_id),
    )


class ForumMention(Base):
    """论坛 @提及。"""
    __tablename__ = "forum_mention"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键")
    post_id = Column(BigInteger, ForeignKey("forum_post.post_id"), comment="帖子ID")
    comment_id = Column(BigInteger, ForeignKey("forum_comment.comment_id"), comment="评论ID")
    mentioned_user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="被提及用户")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")

    __table_args__ = (
        Index("idx_forum_mention_user", mentioned_user_id, created_at),
    )


# ------------------------------
# 内容知识中枢（R0）
# ------------------------------

class Topic(Base):
    """主题字典：theme（主题）/ exam_type（考试类型）"""
    __tablename__ = "topic"

    topic_id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False, unique=True, comment="主题名")
    slug = Column(String(100), nullable=False, unique=True, comment="稳定标识")
    kind = Column(String(20), nullable=False, default="theme", comment="theme/exam_type")
    parent_id = Column(Integer, ForeignKey("topic.topic_id"), nullable=True)
    description = Column(String(500))
    aliases = Column(JSON, comment="别名数组")
    status = Column(Integer, default=1)
    sort_order = Column(Integer, default=1)

    __table_args__ = (
        Index("idx_topic_kind", kind),
    )


class KgRelationType(Base):
    """关系类型注册表：新增关系只加一行"""
    __tablename__ = "kg_relation_type"

    relation = Column(String(40), primary_key=True)
    description = Column(String(200))
    directed = Column(Integer, default=1)
    src_types = Column(Text, comment="JSON 数组")
    dst_types = Column(Text, comment="JSON 数组")


class KgEdge(Base):
    """薄图边：只存 (type,id) 指针，不复制正文"""
    __tablename__ = "kg_edge"

    edge_id = Column(Integer, primary_key=True, autoincrement=True)
    src_type = Column(String(20), nullable=False)
    src_id = Column(BigInteger, nullable=False)
    dst_type = Column(String(20), nullable=False)
    dst_id = Column(BigInteger, nullable=False)
    relation = Column(String(40), nullable=False)
    weight = Column(Float, default=1.0)
    confidence = Column(Float, default=1.0)
    origin = Column(String(20), default="rule", comment="rule/llm/human")
    created_at = Column(DateTime, default=datetime.now)

    __table_args__ = (
        UniqueConstraint("src_type", "src_id", "dst_type", "dst_id", "relation",
                         name="uq_kg_edge"),
        Index("idx_kg_src", src_type, src_id, relation),
        Index("idx_kg_dst", dst_type, dst_id, relation),
    )


class ContentSource(Base):
    """统一来源：金句/新闻/招考共用"""
    __tablename__ = "content_source"

    source_id = Column(Integer, primary_key=True, autoincrement=True)
    content_type = Column(String(20), nullable=False, comment="quote/news/recruitment")
    content_id = Column(BigInteger, nullable=False)
    source_type = Column(String(20), nullable=False, comment="obsidian/rss/web/official/manual")
    url = Column(String(1000), nullable=False, default="")
    publisher = Column(String(200))
    author = Column(String(200))
    published_at = Column(String(40))
    fetched_at = Column(DateTime)
    trust_level = Column(Integer, default=50)
    content_hash = Column(String(64))
    snapshot_path = Column(String(500))
    license = Column(String(200))

    __table_args__ = (
        UniqueConstraint("content_type", "content_id", "url", name="uq_content_source"),
        Index("idx_source_content", content_type, content_id),
    )


class ContentEvidence(Base):
    """多模态证据：图片/PDF/二维码等"""
    __tablename__ = "content_evidence"

    evidence_id = Column(Integer, primary_key=True, autoincrement=True)
    content_type = Column(String(20), nullable=False)
    content_id = Column(BigInteger, nullable=False)
    media_type = Column(String(20), nullable=False, comment="image/pdf/audio/video")
    path = Column(String(500), nullable=False)
    sha256 = Column(String(64), index=True)
    ocr_text = Column(Text)
    caption = Column(String(500))
    source_id = Column(Integer, ForeignKey("content_source.source_id"), nullable=True)
    created_at = Column(DateTime, default=datetime.now)

    __table_args__ = (
        Index("idx_evidence_content", content_type, content_id),
    )


class UserNotification(Base):
    """统一站内信（学生/教师/管理员共用）。"""
    __tablename__ = "user_notification"

    notification_id = Column(Integer, primary_key=True, autoincrement=True, comment="通知ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="接收人")
    type = Column(String(20), nullable=False, default="system", comment="feedback/forum/mention/system")
    title = Column(String(200), nullable=False, comment="标题")
    content = Column(Text, comment="正文")
    link = Column(String(300), comment="前端路由")
    related_type = Column(String(20), comment="关联类型")
    related_id = Column(BigInteger, comment="关联ID")
    is_read = Column(Integer, default=0, comment="0未读/1已读")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")

    __table_args__ = (
        Index("idx_notification_user_read", user_id, is_read, created_at),
    )


class ForumModeration(Base):
    """论坛内容删除/复核记录。

    action: TEACHER_HIDE / ADMIN_DELETE / RESTORE
    status: PENDING / APPROVED / REJECTED / RESTORED
    """
    __tablename__ = "forum_moderation"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键")
    target_type = Column(String(10), nullable=False, comment="POST/COMMENT")
    target_id = Column(BigInteger, nullable=False, comment="目标ID")
    action = Column(String(20), nullable=False, comment="TEACHER_HIDE/ADMIN_DELETE/RESTORE")
    reason = Column(String(200), comment="原因")
    actor_id = Column(BigInteger, comment="操作人")
    status = Column(String(16), nullable=False, default="PENDING", comment="PENDING/APPROVED/REJECTED/RESTORED")
    reviewed_by = Column(BigInteger, comment="复核人")
    reviewed_at = Column(DateTime, comment="复核时间")
    review_note = Column(String(200), comment="复核意见")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")

    __table_args__ = (
        Index("idx_moderation_status", status, created_at),
        Index("idx_moderation_target", target_type, target_id),
    )


class QuoteReview(Base):
    """金句审核流水（R1）"""
    __tablename__ = "quote_review"

    review_id = Column(Integer, primary_key=True, autoincrement=True)
    quote_id = Column(BigInteger, ForeignKey("essay_quote.quote_id"), nullable=False)
    reviewer_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=True)
    action = Column(String(20), nullable=False, comment="approve/reject/request_changes/archive")
    reason = Column(Text)
    diff_json = Column(Text, comment="状态迁移 JSON")
    created_at = Column(DateTime, default=datetime.now)

    quote = relationship("EssayQuote")
    reviewer = relationship("SysUser")

    __table_args__ = (
        Index("idx_quote_review_quote", quote_id, created_at),
        Index("idx_quote_review_reviewer", reviewer_id, created_at),
    )


class DailyQuote(Base):
    """每日金句预生成（R1）"""
    __tablename__ = "daily_quote"

    quote_date = Column(String(10), primary_key=True, comment="YYYY-MM-DD")
    quote_id = Column(BigInteger, ForeignKey("essay_quote.quote_id"), nullable=False)
    algorithm_version = Column(String(20), default="datehash-v1")
    fallback_used = Column(Integer, default=0, comment="1=近30天候选耗尽后回退全池")
    created_at = Column(DateTime, default=datetime.now)

    quote = relationship("EssayQuote")


class ChatSession(Base):
    """联考小智 - 对话会话表"""
    __tablename__ = "chat_session"

    session_id = Column(Integer, primary_key=True, autoincrement=True, comment="会话ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    title = Column(String(100), nullable=False, default="新会话", comment="会话标题")
    scene = Column(String(20), default="qa", comment="场景: psychological/qa/advice")
    status = Column(Integer, default=1, comment="状态 1正常/0删除")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")

    user = relationship("SysUser")

    __table_args__ = (
        Index("idx_chat_session_user", user_id),
        Index("idx_chat_session_update", update_time),
    )


class ChatMessage(Base):
    """联考小智 - 对话消息表"""
    __tablename__ = "chat_message"

    message_id = Column(Integer, primary_key=True, autoincrement=True, comment="消息ID")
    session_id = Column(Integer, ForeignKey("chat_session.session_id"), nullable=False, comment="会话ID")
    role = Column(String(10), nullable=False, comment="角色: user/assistant")
    content = Column(Text, nullable=False, comment="消息内容")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")

    session = relationship("ChatSession")

    __table_args__ = (
        Index("idx_chat_message_session", session_id),
        Index("idx_chat_message_create", create_time),
    )


class UserNotify(Base):
    """模块4 v2 - 站内提醒表（每日任务未完成提醒等）"""
    __tablename__ = "user_notify"

    notify_id = Column(Integer, primary_key=True, autoincrement=True, comment="提醒ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    content = Column(String(500), nullable=False, comment="提醒内容")
    notify_type = Column(String(20), default="task_remind", comment="类型: task_remind/system")
    read_flag = Column(Integer, default=0, comment="已读 0未读/1已读")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")

    user = relationship("SysUser")

    __table_args__ = (
        Index("idx_notify_user", user_id),
        Index("idx_notify_read", read_flag),
    )


class UserMemory(Base):
    """模块7 v2 - 长期记忆表（关键事实：目标分数/弱项/承诺行动/里程碑等）"""
    __tablename__ = "user_memory"

    memory_id = Column(Integer, primary_key=True, autoincrement=True, comment="记忆ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    memory_type = Column(String(30), default="fact", comment="类型: goal_score/weak_subject/daily_hours/exam_date/grade/action/milestone")
    content = Column(String(500), nullable=False, comment="记忆内容")
    source = Column(String(30), default="profile", comment="来源: profile/plan/agent/manual")
    expire_at = Column(DateTime, nullable=True, comment="过期时间（可空=长期有效）")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")

    user = relationship("SysUser")

    __table_args__ = (
        Index("idx_memory_user_type", user_id, memory_type),
    )


class KnowledgeNode(Base):
    """模块7 Phase3 - 知识库节点（Obsidian 自生长知识库入库后的图谱节点）"""
    __tablename__ = "knowledge_node"

    node_id = Column(Integer, primary_key=True, autoincrement=True, comment="节点ID")
    title = Column(String(200), nullable=False, comment="节点标题")
    category = Column(String(30), default="exam_point", comment="分类: law/recruit/exam_point/wrong")
    content = Column(Text, comment="节点内容（Markdown）")
    source = Column(String(200), comment="来源（vault 路径/链接）")
    status = Column(String(20), default="pending", comment="状态: pending/approved")
    submitter_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=True, comment="提交人")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")

    __table_args__ = (
        Index("idx_knowledge_category", category),
        Index("idx_knowledge_status", status),
    )


class KnowledgeRelation(Base):
    """模块7 Phase3 - 知识图谱关系（轻量边）"""
    __tablename__ = "knowledge_relation"

    rel_id = Column(Integer, primary_key=True, autoincrement=True, comment="关系ID")
    from_node = Column(Integer, ForeignKey("knowledge_node.node_id"), nullable=False, comment="源节点")
    to_node = Column(Integer, ForeignKey("knowledge_node.node_id"), nullable=False, comment="目标节点")
    rel_type = Column(String(30), default="related", comment="关系: related/contains/leads_to")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")

    __table_args__ = (
        Index("idx_knowledge_rel_from", from_node),
        Index("idx_knowledge_rel_to", to_node),
    )


class PracticeDraft(Base):
    """练习草稿表（未完成答题卡，跨设备续答）

    与 practice_record 严格分离：草稿是中间态，交卷后才写正式练习记录，
    避免未完成的答题污染统计口径。试卷型未完成不走本表，
    直接复用 exam_record.is_completed=0 + exam_answer_detail。
    """
    __tablename__ = "practice_draft"

    draft_id = Column(Integer, primary_key=True, autoincrement=True, comment="草稿ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    scope = Column(String(20), nullable=False, comment="范围: type/subject/paper")
    scope_key = Column(String(100), nullable=False, comment="范围键, 如 1:12（subject_id:type_id）")
    questions = Column(Text, comment="题序 JSON: [question_id, ...]")
    answers = Column(Text, comment="答案 JSON: {\"12\":\"A\"}")
    cursor = Column(Integer, default=0, comment="当前题序位置")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.now, comment="更新时间")
    expires_at = Column(DateTime, comment="过期时间（默认 30 天）")

    user = relationship("SysUser")

    __table_args__ = (
        UniqueConstraint("user_id", "scope", "scope_key", name="uk_practice_draft_owner"),
        Index("idx_practice_draft_expires", expires_at),
    )


class UserProfile(Base):
    """模块4 v2 - 用户备考画像表（注册/画像问卷采集，供 PlanAgent 推理）"""
    __tablename__ = "user_profile"

    profile_id = Column(Integer, primary_key=True, autoincrement=True, comment="画像ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, unique=True, comment="用户ID")
    grade = Column(String(20), nullable=True, comment="年级: 大一/大二/大三/大四/应届")
    target_score = Column(String(30), nullable=True, comment="目标分数（如 220/行测70/公专85）")
    self_level = Column(String(20), nullable=True, comment="水平自评: 零基础/入门/有基础/冲刺")
    daily_hours = Column(Float, nullable=True, comment="每日可学时长 1-8 小时")
    subject_strengths = Column(Text, nullable=True, comment="强项科目 JSON 数组")
    subject_weaknesses = Column(Text, nullable=True, comment="弱项科目 JSON 数组")
    exam_date = Column(String(10), nullable=True, comment="备考截止日期 YYYY-MM-DD")
    target_region = Column(String(50), nullable=True, comment="岗位意向地区")
    target_post = Column(String(100), nullable=True, comment="岗位意向/方向")
    degree = Column(String(20), comment="学历")
    major_name = Column(String(100), comment="专业名称")
    major_category = Column(String(100), comment="专业大类")
    graduation_year = Column(Integer, comment="毕业年份")
    fresh_grad = Column(Integer, comment="是否应届 1/0")
    age = Column(Integer, comment="年龄")
    political_status = Column(String(20), comment="政治面貌")
    gender = Column(String(10), comment="性别")
    veteran = Column(Integer, default=0, comment="退役士兵")
    grassroots_years = Column(Integer, default=0, comment="基层年限")
    physical_ok = Column(Integer, comment="体能自评")
    preferred_regions = Column(JSON, comment="意向地区")
    preferred_categories = Column(JSON, comment="意向考试类型")
    eligibility_completed = Column(Integer, default=0)
    eligibility_updated_at = Column(DateTime)
    self_intro = Column(Text, nullable=True, comment="自由文本自述：用户自行说明的学习情况")
    profile_status = Column(Integer, default=0, comment="画像完成度 0未完成/1已完成")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")

    user = relationship("SysUser")

    __table_args__ = (
        Index("idx_profile_user", user_id),
        Index("idx_profile_status", profile_status),
    )


class ForumDraft(Base):
    """论坛发帖草稿。

    每人一条（user_id 唯一），保存方式为覆盖式 upsert：
    前端「存为草稿」反复点击不会产生多条脏数据。
    """

    __tablename__ = "forum_draft"

    draft_id = Column(Integer, primary_key=True, autoincrement=True, comment="草稿ID")
    user_id = Column(
        BigInteger,
        ForeignKey("sys_user.user_id"),
        nullable=False,
        unique=True,
        comment="草稿所有者",
    )
    title = Column(String(200), default="", comment="标题")
    content = Column(Text, default="", comment="正文")
    attachments = Column(JSON, comment="附件列表JSON:[{name,url,size,type}]")
    visibility = Column(String(16), default="ALL", comment="可见范围: ALL | CLASSES")
    visible_classes = Column(JSON, comment="可见班级名列表")
    is_top = Column(Integer, default=0, comment="是否置顶（仅教师/管理员可用）")
    # v4（2026-11-04）：记住发帖人的 AI 标题开关，重开弹窗时恢复
    ai_title_enabled = Column(Integer, default=1, comment="是否允许AI总结标题(0/1)")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")

    user = relationship("SysUser")


class ForumPostDraft(Base):
    """多草稿箱（2026-12-02）：同一用户可保存多条发帖草稿。

    与旧 forum_draft（user_id 唯一）并存，避免 SQLite 旧唯一约束迁移风险；
    新接口只读写本表，旧表首条在首次读取时自动迁移。
    """

    __tablename__ = "forum_post_draft"

    draft_id = Column(Integer, primary_key=True, autoincrement=True, comment="草稿ID")
    user_id = Column(
        BigInteger,
        ForeignKey("sys_user.user_id"),
        nullable=False,
        index=True,
        comment="草稿所有者",
    )
    content = Column(Text, default="", comment="正文 HTML")
    content_format = Column(String(8), default="HTML", comment="TEXT | HTML")
    attachments = Column(JSON, comment="附件列表JSON:[{name,url,size,type}]")
    visibility = Column(String(16), default="ALL", comment="可见范围: ALL | CLASSES")
    visible_classes = Column(JSON, comment="可见班级名列表")
    is_top = Column(Integer, default=0, comment="是否置顶（仅教师/管理员可用）")
    ai_title_enabled = Column(Integer, default=1, comment="兼容旧字段，不再展示")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")

    user = relationship("SysUser")


# ------------------------------
# 管理员端用户与权限合并（2026-11）
# ------------------------------

class UserPermissionOverride(Base):
    """用户级权限覆盖：在角色基线与能力包之上做加授/拒绝。

    为什么单独建表而不复用 UserCapability：
    - UserCapability 的语义是“能力包”，没有 deny、到期、批次撤销；
    - 通用权限码最长 64 字符，能力码只有 32；
    - 本表需要按权限码聚合做权限矩阵与审计。
    """
    __tablename__ = "user_permission_override"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="被授权用户")
    permission_code = Column(String(64), nullable=False, comment="权限码")
    effect = Column(String(8), nullable=False, comment="grant/deny")
    scope_type = Column(String(16), nullable=False, default="global", comment="global/subject/class")
    scope_id = Column(BigInteger, nullable=False, default=0, comment="范围ID，global 固定 0")
    scope_key = Column(String(64), nullable=False, default="", comment="范围键，class 用班级名")
    status = Column(String(16), nullable=False, default="active", comment="active/revoked/expired")
    reason = Column(String(255), nullable=False, default="", comment="变更原因")
    granted_by = Column(BigInteger, ForeignKey("sys_user.user_id"), comment="操作人")
    granted_at = Column(DateTime, default=datetime.now, comment="授权时间")
    expires_at = Column(DateTime, comment="到期时间，空=永久")
    revoked_by = Column(BigInteger, ForeignKey("sys_user.user_id"), comment="撤销人")
    revoked_at = Column(DateTime, comment="撤销时间")
    batch_id = Column(String(36), comment="变更批次")
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="最后更新时间")

    __table_args__ = (
        UniqueConstraint(
            "user_id", "permission_code", "scope_type", "scope_id",
            name="uk_user_permission_override",
        ),
        Index("idx_permission_override_user_status", "user_id", "status"),
        Index("idx_permission_override_code_status", "permission_code", "status"),
        Index("idx_permission_override_batch", "batch_id"),
    )


class PermissionChangeBatch(Base):
    """权限变更批次：保存 before/after，用于审计与 10 分钟内撤销。"""
    __tablename__ = "permission_change_batch"

    batch_id = Column(String(36), primary_key=True, comment="批次ID")
    operator_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="操作人")
    action = Column(String(32), nullable=False, comment="grant/deny/inherit/apply_template/role_template_update")
    target_count = Column(Integer, default=0, comment="目标用户数")
    reason = Column(String(255), nullable=False, default="", comment="操作原因")
    before_json = Column(Text, comment="变更前快照 JSON")
    after_json = Column(Text, comment="变更后快照 JSON")
    undo_deadline = Column(DateTime, comment="撤销截止时间")
    undone_at = Column(DateTime, comment="撤销时间")
    undone_by = Column(BigInteger, comment="撤销人")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")

    __table_args__ = (
        Index("idx_permission_batch_operator", "operator_id", "created_at"),
        Index("idx_permission_batch_created", "created_at"),
    )



class MaterialShare(Base):
    """资料卡分享记录（B2）：一张卡同时最多一条分享。"""

    __tablename__ = "material_share"

    share_id = Column(Integer, primary_key=True, autoincrement=True)
    material_id = Column(BigInteger, nullable=False, comment="源卡片ID")
    owner_id = Column(BigInteger, nullable=False, comment="分享者ID")
    scope = Column(String(20), default="public", comment="public/org")
    status = Column(Integer, default=1, comment="1可领取/0已撤回")
    adopted_count = Column(Integer, default=0, comment="被领取次数")
    create_time = Column(DateTime, default=datetime.now, comment="分享时间")

    __table_args__ = (
        Index("ux_material_share_material", material_id, unique=True),
        Index("idx_material_share_owner", owner_id),
    )


class MaterialAdoptLog(Base):
    """领取记录（B2）：每人每分享仅一次。"""

    __tablename__ = "material_adopt_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    share_id = Column(Integer, nullable=False, comment="分享ID")
    user_id = Column(BigInteger, nullable=False, comment="领取人")
    created_id = Column(BigInteger, nullable=False, comment="复制出的新卡ID")
    create_time = Column(DateTime, default=datetime.now, comment="领取时间")

    __table_args__ = (
        Index("ux_adopt_share_user", share_id, user_id, unique=True),
    )


class JobTimelineNode(Base):
    """招考公告/职位关键时间节点。"""

    __tablename__ = "job_timeline_node"

    node_id = Column(Integer, primary_key=True, autoincrement=True)
    recruitment_id = Column(Integer, ForeignKey("recruitment_info.recruitment_id"), nullable=True)
    post_id = Column(Integer, ForeignKey("police_post.post_id"), nullable=True)
    node_type = Column(String(30), nullable=False)
    title = Column(String(100), nullable=False)
    start_at = Column(String(50))
    end_at = Column(String(50))
    evidence = Column(Text)
    confidence = Column(Float, default=0.0)
    created_at = Column(DateTime, default=datetime.now)


class UserJobTask(Base):
    """用户报名材料待办。"""

    __tablename__ = "user_job_task"

    task_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False)
    post_id = Column(Integer, ForeignKey("police_post.post_id"), nullable=False)
    task_code = Column(String(50), nullable=False)
    title = Column(String(200), nullable=False)
    due_at = Column(String(50))
    status = Column(Integer, default=0, comment="0待办/1完成")
    source = Column(String(20), default="auto")
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    __table_args__ = (
        UniqueConstraint("user_id", "post_id", "task_code", name="uq_user_job_task"),
        Index("idx_job_task_user", user_id, status),
    )


class JobReminder(Base):
    """招考时间节点提醒计划。"""

    __tablename__ = "job_reminder"

    reminder_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False)
    post_id = Column(Integer, ForeignKey("police_post.post_id"), nullable=False)
    node_type = Column(String(30), nullable=False)
    remind_at = Column(DateTime, nullable=False)
    sent_at = Column(DateTime)
    channel = Column(String(20), default="notification")
    status = Column(String(20), default="pending")
    created_at = Column(DateTime, default=datetime.now)

    __table_args__ = (
        UniqueConstraint("user_id", "post_id", "node_type", "remind_at", name="uq_job_reminder"),
        Index("idx_job_reminder_due", remind_at, status),
    )


class JobHistoryStat(Base):
    """历年进面分数/报录比导入数据。"""

    __tablename__ = "job_history_stat"

    stat_id = Column(Integer, primary_key=True, autoincrement=True)
    post_id = Column(Integer, ForeignKey("police_post.post_id"), nullable=True)
    recruitment_id = Column(Integer, ForeignKey("recruitment_info.recruitment_id"), nullable=True)
    province = Column(String(50))
    employer = Column(String(200))
    job_name = Column(String(300))
    post_type = Column(String(50))
    year = Column(Integer, nullable=False)
    min_score = Column(Float)
    avg_score = Column(Float)
    applicants = Column(Integer)
    plan_count = Column(Integer)
    ratio = Column(String(30))
    source_name = Column(String(200))
    source_url = Column(String(500))
    confidence = Column(Float, default=1.0)
    created_at = Column(DateTime, default=datetime.now)


class UserJobCompare(Base):
    """用户岗位对比篮，最多 3 个。"""

    __tablename__ = "user_job_compare"

    compare_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False)
    post_id = Column(Integer, ForeignKey("police_post.post_id"), nullable=False)
    created_at = Column(DateTime, default=datetime.now)

    __table_args__ = (
        UniqueConstraint("user_id", "post_id", name="uq_user_job_compare"),
        Index("idx_job_compare_user", user_id),
    )


class RecruitmentSourceStatus(Base):
    """招考来源采集状态。"""

    __tablename__ = "recruitment_source_status"

    source_key = Column(String(50), primary_key=True)
    source_name = Column(String(100), nullable=False)
    status = Column(String(20), default="configured")
    last_error = Column(Text)
    last_run_at = Column(DateTime)
    fetched = Column(Integer, default=0)
    inserted = Column(Integer, default=0)


class JobParseRun(Base):
    """LLM 岗位解析任务记录。"""

    __tablename__ = "job_parse_run"

    run_id = Column(Integer, primary_key=True, autoincrement=True)
    recruitment_id = Column(Integer, ForeignKey("recruitment_info.recruitment_id"), nullable=False)
    status = Column(String(20), default="pending")
    model = Column(String(100))
    error = Column(Text)
    created_at = Column(DateTime, default=datetime.now)

class FocusRecord(Base):
    """番茄钟专注记录（模块4 · 4-1 专注力热力图的数据源）"""
    __tablename__ = "focus_record"

    record_id = Column(Integer, primary_key=True, autoincrement=True, comment="记录ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    started_at = Column(DateTime, nullable=False, comment="本次专注开始时间")
    ended_at = Column(DateTime, nullable=False, comment="本次专注结束时间")
    minutes = Column(Integer, default=0, comment="实际专注分钟数")
    mode = Column(String(10), default="focus", comment="focus/break")
    source = Column(String(20), default="widget", comment="来源 widget/immersive/plan")
    created_at = Column(DateTime, default=datetime.now, comment="写入时间")

    __table_args__ = (
        Index("idx_focus_user_time", user_id, started_at),
        {"sqlite_autoincrement": True},
    )

class StudyPlanSnapshot(Base):
    """备考方案版本快照（模块4 · 7-4 双栏 diff 的数据基础）"""
    __tablename__ = "study_plan_snapshot"

    snapshot_id = Column(Integer, primary_key=True, autoincrement=True, comment="快照ID")
    user_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, comment="用户ID")
    plan_id = Column(Integer, nullable=True, comment="所属计划ID")
    version = Column(Integer, default=1, comment="同计划内的版本号")
    payload = Column(Text, comment="快照内容JSON(summary/phases/tasks)")
    task_count = Column(Integer, default=0, comment="快照内任务数")
    created_at = Column(DateTime, default=datetime.now, comment="生成时间")

    __table_args__ = (
        Index("idx_snapshot_user_plan", user_id, plan_id, version),
    )


class MaterialParseJob(Base):
    """docx 试卷解析任务（T68 / B1，2026-11-26）

    为什么要单独一张表：解析是"上传 → 解析 → 预览确认 → 入库"的多步流程，
    草稿（draft_json）必须落库，否则刷新页面/换设备就要重传；
    也便于失败重试与统计（多少题、多少题缺答案）。
    """
    __tablename__ = "material_parse_job"

    job_id = Column(BigInteger, primary_key=True, autoincrement=True)
    uploader_id = Column(BigInteger, ForeignKey("sys_user.user_id"), nullable=False, index=True)
    subject = Column(String(20), nullable=False, comment="xingce/shenlun/gongzhuan")
    material_id = Column(Integer, ForeignKey("study_material.material_id"), nullable=True,
                         comment="确认后关联的资料")
    paper_id = Column(BigInteger, nullable=True, comment="确认后建出的 exam_paper")
    file_name = Column(String(255), comment="题本文件名")
    answer_file_name = Column(String(255), comment="答案文件名（可选，配对上传）")
    status = Column(String(16), default="parsing", comment="parsing/ready/confirmed/failed")
    question_count = Column(Integer, default=0)
    answer_count = Column(Integer, default=0)
    draft_json = Column(Text, comment="解析出的题目草稿（JSON 数组）")
    error = Column(String(500))
    # D85（2026-11-26）：确认建卷后要把**原始题本**挂成资料原件，否则"解析建的卷"没有原件可预览，
    # 与"上传建卷"产物不一致。解析时就把字节落到内容寻址存储，这里只记相对路径与校验值；
    # 老任务这三列为空 → confirm 时跳过挂原件（不报错）。
    stored_path = Column(String(255), comment="题本原件在 material_files 根下的相对路径")
    file_sha256 = Column(String(64), comment="题本原件 sha256（内容寻址，重传去重也用它）")
    file_size = Column(BigInteger, comment="题本原件的字节数")
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class ReviewSchedule(Base):
    """艾宾浩斯复习排程（M3）：一题一行，按记忆稳定度推算下次到期。

    为什么单独建表而不复用 wrong_question_personal：
    错题集回答"哪些题错了"，复习排程回答"什么时候该再看一遍"，
    两者的生命周期不同（错题可被移除，排程要保留记忆成长轨迹）。
    """

    __tablename__ = "review_schedule"

    schedule_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, nullable=False)
    question_id = Column(BigInteger, nullable=False)
    subject_id = Column(Integer)
    point_id = Column(Integer)
    stability = Column(Float, nullable=False, default=2.2, comment="记忆稳定度 S（天）")
    difficulty = Column(Float, nullable=False, default=0.5, comment="难度 D ∈ [0,1]")
    reps = Column(Integer, nullable=False, default=0, comment="成功复习次数")
    lapses = Column(Integer, nullable=False, default=0, comment="答错次数")
    last_review_at = Column(DateTime)
    next_due_at = Column(DateTime, nullable=False)
    last_result = Column(Integer, comment="1 对 / 0 错")
    rescue_mode = Column(Integer, nullable=False, default=0, comment="连续 3 天未复习的补救态")
    create_time = Column(DateTime, nullable=False, default=datetime.now)
    update_time = Column(DateTime, nullable=False, default=datetime.now)

    __table_args__ = (
        UniqueConstraint("user_id", "question_id", name="uq_review_user_question"),
        Index("ix_review_due", "user_id", "next_due_at"),
    )


class ReviewLog(Base):
    """复习流水（M3）：一次作答一行，用于参数校准与效果评估。"""

    __tablename__ = "review_log"

    log_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, nullable=False)
    question_id = Column(BigInteger, nullable=False)
    result = Column(Integer, nullable=False, comment="1 对 / 0 错")
    elapsed_ms = Column(Integer)
    stability_before = Column(Float)
    stability_after = Column(Float)
    interval_days = Column(Integer)
    reviewed_at = Column(DateTime, nullable=False, default=datetime.now)

    __table_args__ = (
        Index("ix_review_log_user", "user_id", "reviewed_at"),
    )

