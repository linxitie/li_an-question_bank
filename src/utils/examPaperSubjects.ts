/**
 * 学生 / 老师 / 管理员上传「考试试卷」时可选科目的统一口径。
 *
 * 2026-11-27 用户要求：现有试卷只有公专、行测这类**纯选择题**卷，
 * 申论是主观题（写作），没有可自动判分的客观题，先不参与考试建卷，
 * 故三端的「考试试卷」上传/解析建卷里都去掉「申论」这一项。
 *
 * 注意：这里只约束**考试试卷**场景。资料类上传（讲义 / 文章 / 卡片）
 * 仍然保留申论——那些不是卷子，与判分无关。
 */

export type ExamPaperSubject = 'xingce' | 'gongzhuan';

/** 考试试卷允许的科目（顺序即展示顺序） */
export const EXAM_PAPER_SUBJECTS: Array<{ value: ExamPaperSubject; label: string }> = [
  { value: 'xingce', label: '行测' },
  { value: 'gongzhuan', label: '公专' },
];

/** 申论不在考试试卷范围内 */
export function isExamPaperSubject(v: string): v is ExamPaperSubject {
  return v === 'xingce' || v === 'gongzhuan';
}

/**
 * 把可能非法的科目纠正为考试试卷可用科目。
 * 用于「用户先选了申论，再把类型切成试卷」这种顺序——避免提交一个被后端拒绝的科目。
 */
export function normalizeExamPaperSubject(v: string, fallback: ExamPaperSubject = 'gongzhuan'): ExamPaperSubject {
  return isExamPaperSubject(v) ? v : fallback;
}
