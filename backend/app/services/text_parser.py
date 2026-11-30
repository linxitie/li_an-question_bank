"""
题目文本智能解析与匹配引擎

功能：
1. 文本标准化（用于相似度比较和去重）
2. 模糊去重检测（相似度 > 80% 视为重复）
3. 统一题号提取器（支持6+种格式）
4. 答案模式提取器（支持10+种模式）
5. 跨格式题号映射
6. 位置兜底匹配
7. 智能匹配主入口（用于分离导入）
"""
import json
import re
import os
import logging
import unicodedata
from difflib import SequenceMatcher
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# ============ UTB ID 清洗 ============

# UTB ID 正则：UTB + 8位以上十六进制 + 可选的 -选项X-N 后缀
UTB_PATTERN = re.compile(r'UTB[a-f0-9]{8,}(?:[-－]\s*选项[A-D]\s*\d*)?', re.IGNORECASE)
# 题号前缀正则：第X题：/第X题 /
QNUM_PREFIX_PATTERN = re.compile(r'^第\s*\d+\s*题[：:]\s*')
# 选项中的UTB ID变体：UTB7df857a7-选项A-5 / UTB7df857a7-选项B
UTB_OPTION_PATTERN = re.compile(r'UTB[a-f0-9]{8,}[-－]\s*选项[A-D][-－]?\d*', re.IGNORECASE)
# 独立选项标签清理（如 "A.\nUTB7df857a7-选项A-5" 保留A.但清理UTB部分）
UTB_LINE_PATTERN = re.compile(r'(?:^|\n)\s*[A-H]\s*[.、．）\]]\s*UTB[a-f0-9]{8,}[-－]?\s*选项?[A-H]?[-－]?\d*\s*', re.IGNORECASE)

def clean_question_text(text: str) -> str:
    """
    统一清洗题目文本：移除 UTB ID、题号前缀、多余空白
    适用场景：导入入库前、校验前、显示前（三重保险）
    """
    if not text:
        return text
    # 1. 移除 UTBxxxxxxxx 及其变体 (UTB7df857a7-选项A-5)
    text = UTB_PATTERN.sub('', text)
    # 2. 移除选项中的UTB ID变体
    text = UTB_OPTION_PATTERN.sub('', text)
    # 3. 移除"第X题："前缀
    text = QNUM_PREFIX_PATTERN.sub('', text)
    # 3.5 P3.1 剥离尾部粘连的分节头（解析切分残留）：
    #     形如 "...应：（ ） 六、根据以下情境材料，回答71-73题" ——
    #     下一节的材料头被粘连到上一题题干尾部。仅剥离"位于文本末尾"的
    #     分节头（锚定$），保护材料头题自身的开头材料句（B2 识别依赖）。
    text = re.sub(
        r'\s*[一二三四五六七八九十]{1,3}\s*、\s*根据以下[^。]*?回答\s*\d+\s*[-～~—－]\s*\d+\s*题?[。.]?\s*$',
        ' ', text)
    # 4. 合并连续空白行（保留单个换行）
    text = re.sub(r'\n\s*\n', '\n', text)
    # 5. 合并多余空白（保留换行结构）
    text = re.sub(r'[^\S\n]+', ' ', text)
    # 6. 清理每行首尾空白
    lines = [line.strip() for line in text.split('\n')]
    text = '\n'.join(line for line in lines if line)
    # 7. 最终合并为单行（去除换行）
    text = re.sub(r'\s+', ' ', text).strip()
    return text

# ============ 常量 ============

# 去重相似度阈值（>= 此值视为重复）
#
# 历史: 此常量曾在本文件**两处重复定义**（此处 0.75 / "模糊去重"段 0.70），
#       后者静默覆盖前者，是易踩坑的重复定义。现统一为单一声明。
#
# 取值 0.70。阈值越低 -> 越激进地判定为重复。之所以敢取比早先 0.75 更激进的值，
#       是因为 fuzzy_detect_duplicate 额外要求答案标准化后相等（硬约束）：
#       内容相似度只负责"召回"候选，误判由答案硬约束挡掉，两者配合提高准确率。
#
# 注: 早先此处"降低阈值 = 更严格的去重"的注释是反的 —— 降低阈值放宽的是判定门，
#     真正提高准确率的是答案硬约束，而不是阈值本身。
DEDUP_SIMILARITY_THRESHOLD = 0.70

# ============ TextPreprocessor: 文本预处理器 ============

class TextPreprocessor:
    """
    文本预处理器：清理空白、去除干扰、统一题号格式
    """

    # 中文数字映射
    CN_NUM_MAP = {
        '一': '1', '二': '2', '三': '3', '四': '4', '五': '5',
        '六': '6', '七': '7', '八': '8', '九': '9', '十': '10',
        '十一': '11', '十二': '12', '十三': '13', '十四': '14', '十五': '15',
        '十六': '16', '十七': '17', '十八': '18', '十九': '19', '二十': '20',
    }

    def clean_text(self, text: str) -> str:
        """
        文本预处理流程：
        1. 统一编码：UTF-8
        2. 统一字符：全角→半角，中文标点→英文标点
        3. 清理空白：多余空格、换行、制表符
        4. 去除干扰：页眉、页脚、水印、页码
        5. 统一题号格式：所有题号统一为"数字."格式
        """
        if not text:
            return ""

        # 1. 清理空白：移除行内空白（空格、制表符），保留换行符
        text = re.sub(r'[^\S\n]+', '', text)

        # 2. 去除页码
        text = re.sub(r'第\s*\d+\s*页', '', text)
        text = re.sub(r'\d+\s*页', '', text)

        # 3. 去除页眉页脚（常见格式）
        text = re.sub(r'^(.*?)(?:页眉|页脚|水印).*?$', '', text, flags=re.MULTILINE)

        return text

    def normalize_question_numbers(self, text: str) -> str:
        """
        统一题号格式：
        - "一、" → "1."
        - "（1）" → "1."
        - "第1题" → "1."
        - "Q1:" → "1."
        """
        if not text:
            return ""

        # 替换中文数字题号
        for cn, num in self.CN_NUM_MAP.items():
            text = re.sub(re.escape(cn) + r'、', f'{num}.', text)

        # 替换其他格式
        text = re.sub(r'（(\d+)）', r'\1.', text)
        text = re.sub(r'第(\d+)题', r'\1.', text)
        text = re.sub(r'Q(\d+):', r'\1.', text)

        return text


# ============ QuestionNumberRecognizer: 题号识别器 ============

class QuestionNumberRecognizer:
    """
    带置信度的题号识别器，支持多种题号格式。
    """

    # 中文数字映射（长词优先，避免"十"误匹配"十一"）
    CN_NUM_MAP = {
        '二十': 20, '十九': 19, '十八': 18, '十七': 17, '十六': 16,
        '十五': 15, '十四': 14, '十三': 13, '十二': 12, '十一': 11,
        '十': 10, '九': 9, '八': 8, '七': 7, '六': 6,
        '五': 5, '四': 4, '三': 3, '二': 2, '一': 1,
    }

    # 数字题号正则（锚定行首，避免匹配正文中的数字）
    PATTERNS = [
        re.compile(r'^\s*(\d+)\.\s*'),           # 1.
        re.compile(r'^\s*(\d+)、\s*'),           # 1、
        re.compile(r'^\s*(\d+)．\s*'),           # 1．
        re.compile(r'^\s*(\d+)\s*[)）]\s*'),     # 1) / 1）
        re.compile(r'^\s*[\(（](\d+)[)）]\s*'),   # (1) / （1）
        re.compile(r'^\s*\[(\d+)\]\s*'),         # [1]
        re.compile(r'^\s*第(\d+)题\s*'),          # 第1题
        re.compile(r'^\s*Q(\d+)[:：]\s*'),        # Q1: / Q1：
        re.compile(r'^\s*问题(\d+)\s*'),          # 问题1
        re.compile(r'^\s*题(\d+)\s*'),            # 题1
    ]

    def recognize_with_confidence(self, text: str) -> list:
        """
        带置信度的题号识别。
        返回：[{number, position, format, confidence, context}]
        """
        if not text:
            return []

        results = []
        lines = text.split('\n')

        for line_num, line in enumerate(lines):
            stripped = line.strip()
            if not stripped:
                continue

            # 1. 尝试数字题号模式（优先）
            matched = False
            for pattern in self.PATTERNS:
                match = pattern.match(stripped)
                if match:
                    number = int(match.group(1))
                    confidence = 0.8
                    # 连续题号提高置信度
                    if results and number == results[-1]['number'] + 1:
                        confidence = 0.95
                    results.append({
                        'number': number,
                        'position': line_num,
                        'format': pattern.pattern,
                        'confidence': confidence,
                        'context': stripped[:60],
                    })
                    matched = True
                    break

            # 2. 尝试中文数字题号（"一、"、"二、"等）
            if not matched:
                cn_match = re.match(r'^\s*([一二三四五六七八九十]+)、\s*', stripped)
                if cn_match:
                    cn_text = cn_match.group(1)
                    number = self._cn_to_number(cn_text)
                    if number is not None:
                        confidence = 0.8
                        if results and number == results[-1]['number'] + 1:
                            confidence = 0.95
                        results.append({
                            'number': number,
                            'position': line_num,
                            'format': 'cn_number',
                            'confidence': confidence,
                            'context': stripped[:60],
                        })

        return results

    def _cn_to_number(self, cn_text: str) -> Optional[int]:
        """将中文数字转换为阿拉伯数字（长词优先）"""
        for cn, num in self.CN_NUM_MAP.items():
            if cn_text == cn:
                return num
        return None

    def resolve_conflicts(self, candidates: list) -> list:
        """
        解决题号识别冲突。
        使用连续性判断选择最长的连续序列。
        """
        if not candidates:
            return []

        # 按位置排序
        sorted_candidates = sorted(candidates, key=lambda x: x['position'])

        # 选择连续性最好的序列
        best_sequence = []
        current_sequence = [sorted_candidates[0]]

        for i in range(1, len(sorted_candidates)):
            if sorted_candidates[i]['number'] == current_sequence[-1]['number'] + 1:
                current_sequence.append(sorted_candidates[i])
            else:
                if len(current_sequence) > len(best_sequence):
                    best_sequence = current_sequence
                current_sequence = [sorted_candidates[i]]

        if len(current_sequence) > len(best_sequence):
            best_sequence = current_sequence

        return best_sequence


# ============ AnswerExtractor: 答案提取器 ============

class AnswerExtractor:
    """
    从答案文本中提取结构化答案信息，支持多种答案格式。
    """

    # 支持的答案格式
    ANSWER_PATTERNS = [
        r'答案[：:]\s*([A-Da-d]+)',           # 答案：A
        r'参考答案[：:]\s*([A-Da-d]+)',       # 参考答案：AB
        r'正确答案[：:]\s*([A-Da-d]+)',       # 正确答案：ABC
        r'标准答案[：:]\s*([A-Da-d]+)',       # 标准答案：ABCD
        r'Answer[：:]\s*([A-Da-d]+)',         # Answer: A
        r'故本题答案为([A-Da-d]+)',           # 故本题答案为D
        r'本题选([A-Da-d]+)',                 # 本题选AB
        r'应选([A-Da-d]+)',                   # 应选C
    ]

    def extract_with_context(self, text: str, question_block: dict) -> dict:
        """
        带上下文的答案提取。
        输入：答案文本和题目块信息（含 question_type）
        输出：{answer, confidence, format, raw_text}
        """
        if not text:
            return {'answer': '', 'confidence': 0.0, 'format': '', 'raw_text': ''}

        question_type = question_block.get('question_type', '单选题')

        # 尝试所有标准答案格式
        for pattern in self.ANSWER_PATTERNS:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                answer = match.group(1).upper()
                if self.validate_answer(answer, question_type):
                    return {
                        'answer': answer,
                        'confidence': 0.9,
                        'format': pattern,
                        'raw_text': match.group(0),
                    }

        # 回退：尝试提取单个字母
        single_letter_match = re.search(r'\b([A-Da-d])\b', text)
        if single_letter_match:
            answer = single_letter_match.group(1).upper()
            if self.validate_answer(answer, question_type):
                return {
                    'answer': answer,
                    'confidence': 0.7,
                    'format': 'single_letter',
                    'raw_text': single_letter_match.group(0),
                }

        # 论述题/写作题回退：整段文本即为答案
        if question_type in ('论述题', '写作题'):
            cleaned = text.strip()
            if cleaned and self.validate_answer(cleaned, question_type):
                return {
                    'answer': cleaned,
                    'confidence': 0.8,
                    'format': 'full_text',
                    'raw_text': cleaned[:200],
                }

        return {'answer': '', 'confidence': 0.0, 'format': '', 'raw_text': ''}

    def validate_answer(self, answer: str, question_type: str) -> bool:
        """
        验证答案是否合理。
        根据题目类型验证答案格式。
        """
        if question_type in ('单选题', '多选题'):
            return self._validate_choice_answer(answer, question_type)
        elif question_type in ('论述题', '写作题'):
            return len(answer.strip()) >= 50
        else:
            return bool(answer.strip())

    def _validate_choice_answer(self, answer: str, question_type: str) -> bool:
        """
        验证选择题答案格式。
        - 单选题：单个字母 A-D
        - 多选题：多个字母 A-D，按字母顺序排列
        """
        clean_answer = re.sub(r'[\s、,，]', '', answer.upper())

        if question_type == '单选题':
            return bool(re.match(r'^[A-D]$', clean_answer))
        elif question_type == '多选题':
            if not re.match(r'^[A-D]+$', clean_answer):
                return False
            return clean_answer == ''.join(sorted(clean_answer))
        return False


# ============ IntelligentMatcher: 智能匹配引擎 ============

class IntelligentMatcher:
    """
    智能匹配题目和答案，支持多策略降级。
    """

    def __init__(self):
        self.text_preprocessor = TextPreprocessor()
        self.question_recognizer = QuestionNumberRecognizer()
        self.answer_extractor = AnswerExtractor()
        self._similarity_calculator = None
        self._structure_matcher = None

    def _get_similarity_calculator(self):
        if self._similarity_calculator is None:
            from .similarity import SimilarityCalculator
            self._similarity_calculator = SimilarityCalculator()
        return self._similarity_calculator

    def _get_structure_matcher(self):
        if self._structure_matcher is None:
            from .structure_matcher import StructureMatcher
            self._structure_matcher = StructureMatcher()
        return self._structure_matcher

    def match_questions_answers(self, questions_text: str, answers_text: str,
                                paper_name: str = '') -> 'MatchResult':
        """
        智能匹配题目和答案。
        策略：题号分段解析匹配（主要策略）
        """
        if not questions_text or not answers_text:
            return MatchResult(
                match_rate=0.0, matched_count=0, total_questions=0,
                questions=[], unmatched_question_numbers=[], extra_answer_numbers=[],
                analysis_count=0, strategy_used='无数据', details={},
            )

        # 预处理文本
        q_text = self.text_preprocessor.clean_text(questions_text)
        a_text = self.text_preprocessor.clean_text(answers_text)

        # 识别题号
        question_numbers = self.question_recognizer.recognize_with_confidence(q_text)
        question_numbers = self.question_recognizer.resolve_conflicts(question_numbers)

        # 提取题目块
        question_blocks = self._extract_question_blocks(q_text, question_numbers)

        # 提取答案映射
        answer_map = self._extract_answer_map(a_text)

        # 执行匹配
        matched_count = 0
        analysis_count = 0
        no_answer_nums = []

        for block in question_blocks:
            q_num = block['question_number']
            ans_entry = answer_map.get(q_num)

            if ans_entry and ans_entry.get('answer'):
                ans = ans_entry['answer']
                block['answer'] = ans
                matched_count += 1
                if ans_entry.get('analysis') and len(str(ans_entry['analysis'])) > 0:
                    block['analysis'] = ans_entry['analysis']
                    analysis_count += 1
            else:
                no_answer_nums.append(q_num)

        # 计算匹配率
        total = len(question_blocks)
        match_rate = matched_count / total if total > 0 else 0.0

        return MatchResult(
            match_rate=match_rate,
            matched_count=matched_count,
            total_questions=total,
            questions=question_blocks,
            unmatched_question_numbers=no_answer_nums,
            extra_answer_numbers=[],
            analysis_count=analysis_count,
            strategy_used='题号分段解析',
            details={'answer_map_keys': list(answer_map.keys())},
        )

    def _extract_question_blocks(self, text: str, question_numbers: list) -> list:
        """从文本中提取题目块"""
        blocks = []
        lines = text.split('\n')

        current_block = None
        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue

            # 检查是否是新的题号
            matched_new = False
            for q_info in question_numbers:
                num = q_info['number']
                if stripped.startswith(f"{num}.") or stripped.startswith(f"{num}、"):
                    if current_block:
                        blocks.append(current_block)
                    current_block = {
                        'question_number': num,
                        'content': stripped,
                        'options': [],
                        'answer': '',
                        'analysis': '',
                        'question_type': '单选题',
                    }
                    matched_new = True
                    break

            if not matched_new and current_block:
                # 检查是否是选项
                option_match = re.match(r'^([A-D])\.\s*(.*)', stripped)
                if option_match:
                    current_block['options'].append({
                        'key': option_match.group(1),
                        'value': option_match.group(2),
                    })

        if current_block:
            blocks.append(current_block)

        return blocks

    def _extract_answer_map(self, text: str) -> dict:
        """从答案文本中提取答案映射 {题号: {answer, analysis}}"""
        answer_map = {}

        # 策略1：标准答案格式（"答案：A"、"参考答案：AB" 等）
        for pattern in AnswerExtractor.ANSWER_PATTERNS:
            matches = list(re.finditer(pattern, text, re.IGNORECASE))
            for match in matches:
                context = text[max(0, match.start() - 80):match.start()]
                num_match = re.search(r'(\d+)', context)
                if num_match:
                    q_num = int(num_match.group(1))
                    answer = match.group(1).upper()
                    # 尝试提取解析
                    analysis = self._extract_analysis(text, match.end())
                    answer_map[q_num] = {'answer': answer, 'analysis': analysis}

        # 策略2：题号.字母 格式（"1.A"、"2.B" 等，预处理后常见格式）
        num_answer_pattern = re.compile(r'(\d+)\.\s*([A-Da-d]+)')
        for match in num_answer_pattern.finditer(text):
            q_num = int(match.group(1))
            if q_num not in answer_map:
                answer = match.group(2).upper()
                analysis = self._extract_analysis(text, match.end())
                answer_map[q_num] = {'answer': answer, 'analysis': analysis}

        # 策略3：题号 + 单独字母（"1 A"、"2 B" 等空格分隔格式）
        num_space_pattern = re.compile(r'(\d+)\s+([A-Da-d])\b')
        for match in num_space_pattern.finditer(text):
            q_num = int(match.group(1))
            if q_num not in answer_map:
                answer = match.group(2).upper()
                analysis = self._extract_analysis(text, match.end())
                answer_map[q_num] = {'answer': answer, 'analysis': analysis}

        return answer_map

    def _extract_analysis(self, text: str, start_pos: int) -> str:
        """从答案后方提取解析文本"""
        remaining = text[start_pos:start_pos + 500]
        # 匹配"解析："后的内容，直到行尾或下一题号
        analysis_match = re.search(r'解析[：:]\s*(.+?)(?:\n|$)', remaining)
        if analysis_match:
            return analysis_match.group(1).strip()
        return ''

    def evaluate_match_quality(self, result: 'MatchResult') -> dict:
        """
        评估匹配结果质量。
        返回：{match_rate, confidence, consistency, quality_score}
        """
        match_rate = result.match_rate
        confidence = min(match_rate * 1.1, 1.0)
        consistency = 1.0 - (len(result.unmatched_question_numbers) / result.total_questions if result.total_questions > 0 else 0)
        quality_score = match_rate * 0.5 + confidence * 0.3 + consistency * 0.2

        return {
            'match_rate': match_rate,
            'confidence': confidence,
            'consistency': consistency,
            'quality_score': quality_score,
        }


# ============ ContentCleaner: 噪声过滤器 ============

class ContentCleaner:
    """
    过滤文档中的无关内容（页眉、页脚、页码、日期、目录标记等）。
    采用两阶段过滤：行级模式匹配 → 重复行检测。
    """

    # 行级噪声模式 (pattern, label)
    NOISE_PATTERNS = [
        (re.compile(r'^\s*\d{1,4}\s*$'), 'page_number'),            # 纯数字 → 页码
        (re.compile(r'^\d{4}[-/年]\d{1,2}[-/月]\d{1,2}[日]?\s*$'), 'date'),  # 日期
        (re.compile(r'^第\s*\d+\s*页\s*(?:共\s*\d+\s*页)?$'), 'page_label'),  # 第N页
        (re.compile(r'^\s*(?:版权所有|翻印必究|内部资料|机密|绝密|秘密)\s*$'), 'classification'),  # 密级标记
        (re.compile(r'^\s*(?:·\s*\d+\s*·|-\s*\d+\s*-)\s*$'), 'separator'),  # 分隔符 · 1 · / - 1 -
        (re.compile(r'^\s*_{3,}\s*$'), 'hr'),                      # 下划线分隔
        (re.compile(r'^\s*-{3,}\s*$'), 'hr_dash'),                 # 短横线分隔
        (re.compile(r'^\s*\*{3,}\s*$'), 'hr_star'),                # 星号分隔
        (re.compile(r'^https?://\S+$'), 'url'),                    # URL
        (re.compile(r'^(?:扫描|扫一扫|二维码|关注|公众号|微信|QQ)\S*$'), 'social'),  # 社交推广
        # === 第3波：推广/营销/联系方式过滤 ===
        (re.compile(r'(?:来源|整理|编辑|制作|供稿|文\s*[／/]|作者)\s*[：:：]\s*.+'), 'credit_line'),
        (re.compile(r'(?:微信|QQ|手机|电话|联系方式|咨询)\s*[：:：]\s*[\d\w]+'), 'contact'),
        (re.compile(r'关注\s*(?:公众号|微信|微博|抖音|小红书)\s*[：:：]?\s*\S+'), 'social_promo'),
        (re.compile(r'(?:扫码|扫一扫|二维码)\S*'), 'qr_promo'),
        (re.compile(r'(?:上岸|保过|报班|课程咨询|免费领取|加微信|加QQ|联系客服|获取.*更新|一个上岸)\S*'), 'ad'),
        (re.compile(r'(?:gwy\d+|gwyeasy|gk\d+|ht\d+)'), 'account_id'),
        (re.compile(r'(?:淘宝|taobao|拼多多|京东|闲鱼)\S*'), 'ecommerce'),
        (re.compile(r'^\s*(?:更多|全部|查看全文|阅读原文)\s*[：:：]?\s*$'), 'more_link'),
        (re.compile(r'http[s]?://\S+'), 'url_inline'),
    ]

    # 页眉页脚检测：在文档中重复出现 ≥ HEADER_FOOTER_THRESHOLD 次的短行
    HEADER_FOOTER_THRESHOLD = 3
    HEADER_FOOTER_MAX_LENGTH = 60  # 页眉页脚通常较短

    # 内容行豁免：命中这些标记的短行属于"答案/解析"正文数据，
    # 即使重复出现也绝不是页眉页脚。
    # 真实案例1：2016江西答案解析PDF中 "故正确答案为A。" 恰好出现3次
    # （≥阈值且末次位置>0.9）→ 被本机制整组误杀 → 匹配率从100%跌至52.6%，
    # 且幸存的仅是字母组合稀有（<3次）的答案行——症状极具迷惑性。
    # 真实案例2：2019深圳辅警卷判断题的结论写作 "故表述正确。"/"故表述错误。"，
    # 既短又成组重复（10 道判断题），同样被整组误删；随后答案段缺失，
    # 宽松重试从邻近解析文字里抓了 C/D/D/B 当答案。
    # 判断题结论行必须一并豁免，否则重演案例1。
    _ANSWER_LINE_HINT = re.compile(
        r'(?:正确答案|参考答案|标准答案|本题答案|答案\s*[为是:：]|故选|应选|本题选)'
        r'|(?:故|因此|所以|综上)?\s*(?:上述|该|此项|此|本)?\s*(?:表述|说法)\s*(?:是)?\s*'
        r'(?:正确|错误|错|对)\s*[。．.！!]?\s*$'
        r'|本题为判断题'
        r'|(?:正确)?答案\s*(?:为|是)\s*(?:正确|错误|错|对)\s*[。．.！!]?\s*$'
    )

    # === 2026-09-29 新增：页脚/水印专项规则 ===
    # 真实案例：2023年1月7日国考公安专业科目 PDF（16页）
    #   ① 页脚「第 17 页，共 18 页」：NOISE_PATTERNS 的 page_label 模式中间只允许 \s*，
    #      匹配不到中文逗号「，」，真实 PDF 全部使用「，」→ 16页×2处 全部漏网；
    #   ② 水印「小绵羊上岸店 小绵羊上岸店」：Phase2 以「整行完全相同」计数，
    #      而该水印每页重复次数不一（2连/3连/4连…各有变体），每种变体单独计数后
    #      多数不足 HEADER_FOOTER_THRESHOLD → 集体漏网（实测残留 80 处）。

    # 页脚：允许「，,、」分隔（真实 PDF 常见「第 17 页，共 18 页」）
    _PAGE_FOOTER = re.compile(
        r'^第\s*\d+\s*页\s*[，,、]?\s*(?:共\s*\d+\s*页)?\s*$'
    )
    # 页脚变体：「— 17 —」「17 / 18」「17-18」
    _PAGE_FOOTER_ALT = re.compile(
        r'^[—\-–]\s*\d+\s*[—\-–]?\s*$'
        r'|^\d{1,3}\s*[/／\-–]\s*\d{1,3}\s*$'
    )

    # 内容行豁免：命中即视为题目正文，绝不可当噪声删除
    _OPTION_MARK = re.compile(r'(?:^|\s)[A-DＡ-Ｄ][.．、)）]')
    _QNUM_PREFIX = re.compile(r'^\s*\d{1,3}\s*[．.、]')

    @staticmethod
    def _strip_punct(t: str) -> str:
        """取 token 的字词核心（去标点/空白），用于水印同一性比对"""
        return re.sub(r'[^\w\u4e00-\u9fff]', '', t)

    @classmethod
    def _is_page_footer(cls, stripped: str) -> bool:
        """整行是否只是「第N页，共M页」页脚。

        含题号前缀或选项标记时一律返回 False —— 「参见第3页」这类正文表述
        以及「第3页第4题」必须保留，误删会直接损坏题干。
        """
        if cls._OPTION_MARK.search(stripped) or cls._QNUM_PREFIX.match(stripped):
            return False
        return bool(cls._PAGE_FOOTER.match(stripped)
                    or cls._PAGE_FOOTER_ALT.match(stripped))

    @classmethod
    def _is_watermark_line(cls, stripped: str) -> bool:
        """整行是否由同一短词重复 2 次以上构成（水印/推广行）。

        真实案例「小绵羊上岸店 小绵羊上岸店」在不同页重复次数不一，
        Phase2 精确字符串计数无法覆盖，必须按「同一性」而非「字符串相等」判定。
        含题号、选项标记或答案结论标记时一律豁免。
        """
        if cls._OPTION_MARK.search(stripped) or cls._QNUM_PREFIX.match(stripped):
            return False
        if cls._ANSWER_LINE_HINT.search(stripped):
            return False
        tokens = stripped.split()
        if len(tokens) < 2:
            return False
        base = cls._strip_punct(tokens[0])
        if len(base) < 2:          # 过短的 token（如单个数字）不判定，避免误伤
            return False
        return all(cls._strip_punct(t) == base for t in tokens)

    @classmethod
    def clean(cls, lines: List[str]) -> List[str]:
        """
        过滤文本行中的噪声。
        返回过滤后的行列表。
        """
        if not lines:
            return []

        # Phase 1: 行级模式过滤
        # 顺序要点：专项规则先于 NOISE_PATTERNS 判定。页脚/水印若留到后面，
        # 页面文本里紧邻的题号行可能先被拼接，污染「题号在行首」的假设。
        filtered = []
        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue  # 跳过完全空行
            is_noise = False
            # ① 页脚专项（含中文逗号变体）
            if cls._is_page_footer(stripped):
                logger.debug(f"[ContentCleaner] 过滤页脚: {stripped[:50]}")
                is_noise = True
            # ② 水印专项（同一短词重复变体）
            elif cls._is_watermark_line(stripped):
                logger.debug(f"[ContentCleaner] 过滤水印行: {stripped[:50]}")
                is_noise = True
            else:
                for pattern, label in cls.NOISE_PATTERNS:
                    if pattern.match(stripped):
                        logger.debug(f"[ContentCleaner] 过滤噪声({label}): {stripped[:50]}")
                        is_noise = True
                        break
            if not is_noise:
                filtered.append(line)

        if not filtered:
            return filtered

        # Phase 2: 重复短行检测（页眉/页脚特征）
        line_counts: Dict[str, List[int]] = {}
        for i, line in enumerate(filtered):
            stripped = line.strip()
            if len(stripped) <= cls.HEADER_FOOTER_MAX_LENGTH and len(stripped) > 1:
                # 内容行豁免：答案标记行是解析核心数据（见 _ANSWER_LINE_HINT 注释）
                if cls._ANSWER_LINE_HINT.search(stripped):
                    continue
                # 选项行豁免：「A.说法一」这类行是**题目内容**，绝不可当页眉整组删除。
                # 真实事故（tests/test_realworld_formats 江西2016 端到端用例）：
                # 该卷每题选项文本相同，「A.说法一」重复 5 次 ≥ HEADER_FOOTER_THRESHOLD(3)
                # 且 len(indices)>=5，被 Phase2 重复短行检测整组误删 →
                # 题块 options 变 0 → 无选项题门控 block_accepts_letter_answer 拒绝
                # 字母答案 → 匹配率由 100% 跌至 0%。
                # 选项行与页眉页脚形态完全不同（页眉不会长成「A.xxx」），豁免是安全的。
                if cls._OPTION_MARK.search(stripped):
                    continue
                line_counts.setdefault(stripped, []).append(i)

        repeated_indices = set()
        for text, indices in line_counts.items():
            if len(indices) >= cls.HEADER_FOOTER_THRESHOLD:
                # 检查是否均匀分布（页眉页脚的特征：出现在文档开头或结尾附近）
                first_pos = indices[0] / max(len(filtered), 1)
                last_pos = indices[-1] / max(len(filtered), 1)
                if first_pos < 0.1 or last_pos > 0.9 or len(indices) >= 5:
                    logger.debug(f"[ContentCleaner] 过滤重复行(×{len(indices)}): {text[:50]}")
                    repeated_indices.update(indices)

        if repeated_indices:
            filtered = [line for i, line in enumerate(filtered) if i not in repeated_indices]

        return filtered

    @classmethod
    def clean_text(cls, text: str) -> str:
        """对完整文本进行噪声过滤，返回清理后的文本"""
        if not text:
            return ''
        lines = text.split('\n')
        cleaned = cls.clean(lines)
        return '\n'.join(cleaned)

    # 无关图片文件名黑名单
    IRRELEVANT_IMAGE_PATTERNS = [
        re.compile(r'(?:qr|qrcode|二维码|erweima)', re.IGNORECASE),
        re.compile(r'(?:wechat|weixin|微信)', re.IGNORECASE),
        re.compile(r'(?:taobao|淘宝|拼多多|京东|闲鱼|天猫)', re.IGNORECASE),
        re.compile(r'(?:广告|ad|promo|推广)', re.IGNORECASE),
        re.compile(r'(?:logo|图标|头像|avatar)', re.IGNORECASE),
        re.compile(r'(?:公众号|订阅号|gzh)', re.IGNORECASE),
    ]

    @classmethod
    def is_irrelevant_image(cls, filename: str, position_ratio: float = 0.0) -> bool:
        """
        判断图片是否与题目内容无关（二维码、推广图、尾部广告等）。

        Args:
            filename: 图片文件名或路径
            position_ratio: 图片在文档中的位置比例（0.0~1.0），末尾>0.85的图片大概率是广告
        """
        if not filename:
            return False
        # 文档末尾的图片（最后15%）→ 大概率是广告/二维码
        if position_ratio > 0.85:
            return True
        # 文件名匹配黑名单
        basename = os.path.basename(filename) if os.path else filename
        for pattern in cls.IRRELEVANT_IMAGE_PATTERNS:
            if pattern.search(basename):
                return True
        return False

    @classmethod
    def clean_question_content(cls, text: str) -> str:
        """
        对单条题目内容进行深度清洗。

        在 clean_text 基础上额外处理：
        1. 移除尾随的行内 URL
        2. 移除末尾来源/整理行（倒数 3 行内匹配 credit_line）
        3. 移除文档末尾纯推广段落
        4. 移除行内推广关键词（保留题干正文）
        """
        if not text:
            return ''

        # 先执行标准行级清洗
        cleaned = cls.clean_text(text)
        if not cleaned:
            return cleaned

        lines = cleaned.split('\n')
        if not lines:
            return cleaned

        # 逐行处理：移除行内 URL（保留前面的正文）
        url_inline_pattern = re.compile(r'http[s]?://\S+')
        processed = []
        for line in lines:
            stripped = line.strip()
            # 如果整行就是 URL，跳过
            if url_inline_pattern.fullmatch(stripped):
                continue
            # 如果行以 URL 开头，跳过
            if url_inline_pattern.match(stripped):
                continue
            # 移除行尾 URL（保留正文）
            line = url_inline_pattern.sub('', line).strip()
            if line:
                processed.append(line)

        if not processed:
            return ''

        # 从末尾开始检查：移除来源/整理行
        credit_pattern = re.compile(
            r'(?:来源|整理|编辑|制作|供稿|文\s*[／/]|作者)\s*[：:：]'
        )
        tail_remove_count = 0
        for i in range(len(processed) - 1, max(len(processed) - 4, -1), -1):
            line = processed[i].strip()
            if credit_pattern.search(line):
                tail_remove_count += 1
            elif re.search(r'(?:gwy\d+|gwyeasy|gk\d+|微信|公众号|关注|上岸)',
                          line, re.IGNORECASE):
                tail_remove_count += 1
            else:
                break

        if tail_remove_count > 0:
            processed = processed[:len(processed) - tail_remove_count]

        # 移除首尾空行
        while processed and not processed[0].strip():
            processed.pop(0)
        while processed and not processed[-1].strip():
            processed.pop()

        return '\n'.join(processed)


# ============ 增强纯序列匹配 ============

def _match_pure_sequence_enhanced(answer_text: str, question_count: int) -> Dict[int, Dict[str, Optional[str]]]:
    """
    增强版纯序列匹配——处理无题号的纯答案序列。
    支持格式：
    - 空格分隔: "A B C D A B C D"
    - 换行分隔: "A\\nB\\nC\\nD"
    - 逗号分隔: "A,B,C,D"
    - 中文答案: "对 错 对 错"
    - 混合格式: "1A 2B 3C 4D"
    - 连续无分隔: "ABCDABCD"

    校验规则：
    - 提取的答案数 ≈ 题目数(误差<20%) → 高置信度按位置映射
    - 答案数明显少于题目 → 标记为低置信度
    - 答案数为0 → 返回空
    """
    if not answer_text or not answer_text.strip():
        return {}

    text = answer_text.strip()

    # 策略1: 混合格式 "1A 2B 3C 4D" 或 "1.A 2.B 3.C 4.D"
    mixed_pattern = re.compile(r'(?:^|\s)(\d+)\s*[.、．)）]?\s*([A-Da-d对错正确错误是否])(?=\s|$)')
    mixed_matches = mixed_pattern.findall(text)
    if mixed_matches and len(mixed_matches) >= 2:
        result = {}
        for num_str, ans_str in mixed_matches:
            num = int(num_str)
            ans = ans_str.upper()
            if ans in CN_ANSWER_MAP:
                ans = CN_ANSWER_MAP[ans]
            if ans and all(c in "ABCD" for c in str(ans)) and num not in result:
                result[num] = {'answer': ans, 'analysis': None}
        if len(result) >= min(2, question_count * 0.5):
            return result

    # 策略2: 提取所有单独的A-D字母（处理空格/逗号/换行分隔）
    # 先规范化：将所有分隔符替换为空格
    normalized = re.sub(r'[\s,;，；、\n\r]+', ' ', text)
    # 提取所有独立的A-D字母或中文答案
    tokens = normalized.split()
    answers = []
    for token in tokens:
        token_upper = token.strip().upper()
        if len(token_upper) == 1 and token_upper in 'ABCD':
            answers.append(token_upper)
        elif token_upper in CN_ANSWER_MAP:
            answers.append(CN_ANSWER_MAP[token_upper])
        # 也处理中文答案
        elif token in ('对', '正确', '是', '√'):
            answers.append('A')
        elif token in ('错', '错误', '否', '×'):
            answers.append('B')

    if answers:
        # 校验：答案数应与题目数接近
        tolerance = max(2, int(question_count * 0.2))
        if abs(len(answers) - question_count) <= tolerance:
            result = {}
            for i, ans in enumerate(answers):
                result[i + 1] = {'answer': ans, 'analysis': None}
            return result
        elif len(answers) >= question_count * 0.5:
            # 答案偏少但仍有参考价值，标记为低置信度
            result = {}
            for i, ans in enumerate(answers):
                result[i + 1] = {'answer': ans, 'analysis': None}
            return result

    # 策略3: 连续无分隔字符串 "ABCDABCD"（回退已有逻辑）
    # 检查文本是否为纯字母+中文答案序列
    pure = re.sub(r'[\s,;，；、\n\r]+', '', text)
    all_answers = []
    for ch in pure:
        ch_upper = ch.upper()
        if ch_upper in 'ABCD':
            all_answers.append(ch_upper)
        elif ch in ('对', '正', '是', '√'):
            all_answers.append('A')
        elif ch in ('错', '误', '否', '×'):
            all_answers.append('B')

    if all_answers and abs(len(all_answers) - question_count) <= max(3, int(question_count * 0.25)):
        result = {}
        for i, ans in enumerate(all_answers):
            result[i + 1] = {'answer': ans, 'analysis': None}
        return result

    return {}

# 题号提取正则模式（按优先级排列）
# 行首前缀容忍 Markdown 标题标记（"## 1、正确答案是：D"）：部分答案解析 PDF
# 由 Markdown 源生成，题号行带 "# " 前缀，导致行首锚定 \s* 失配、题号整段漏识别
# （真实案例：2017多省联考答案解析 100 题只认出 5 个，匹配率跌至 74%）。
_LINE_START = r'(?:^|\n)[ \t]*(?:#{1,6}[ \t]+)?'
QUESTION_NUMBER_PATTERNS = [
    # 第N题 / 第 N 题 / 第N、题
    ('cn_di', re.compile(r'第\s*(\d+)\s*[题]')),
    # N. / N． / N、 / N．
    ('num_dot', re.compile(_LINE_START + r'(\d+)\s*[.、．]')),
    # (N) / （N）
    ('paren', re.compile(r'[（(]\s*(\d+)\s*[）)]')),
    # [N] / 【N】
    ('bracket', re.compile(r'[\[【]\s*(\d+)\s*[\]】]')),
    # N) / N）
    ('num_close_paren', re.compile(_LINE_START + r'(\d+)\s*[)）]')),
    # 纯数字后跟空格（最宽松，用于纯序列）
    ('bare_num', re.compile(_LINE_START + r'(\d+)\s+(?=[A-Da-d一-鿿])')),
]

# 答案提取正则模式（按优先级排列）
# 捕获组拓宽为含分隔符（、，,;；空白·），修复"A、B、C"只被截取为"A"的多选答案丢失问题。
# range/per_item 仍保持连续字母，交由 parse_answer_sequence 按题号逐题处理（非多选场景）。
ANSWER_PATTERNS = [
    # 【答案】C / 《答案》C / <答案>C / 答案:C
    ('chinese_bracket', re.compile(r'[【《<\[]?\s*答\s*案\s*[】》>\]：:：]\s*([A-Da-d对错正确错误是否、，,;；\s·]+)')),
    # 【答案及解析】D / 答案及解析：D —— 公专答案 PDF 标签（答案后紧跟解析文本）
    ('answer_with_analysis', re.compile(r'[【《<\[]?\s*(?:参考)?\s*答案及解析\s*[】》>\]：:：]\s*([A-Da-d对错正确错误是否、，,;；\s·]+)')),
    # 答案：C / 参考答案：C
    ('chinese_colon', re.compile(r'(?:参考)?答案\s*[：:：]\s*([A-Da-d对错正确错误是否、，,;；\s·]+)')),
    # 正确选项：C / 正确答案: C
    ('correct_option', re.compile(r'(?:正确选项|正确答案|正确)\s*[：:：]\s*([A-Da-d、，,;；\s·]+)')),
    # Answer: C / Answer Key: C
    ('english', re.compile(r'Answer\s*(?:Key)?\s*[：:：]\s*([A-Da-d、，,;；\s·]+)', re.IGNORECASE)),
    # 选C / 选 C
    ('choose', re.compile(r'选\s*([A-Da-d、，,;；\s·]+)')),
    # 连续答案序列: 1-5: ABCCD
    ('range', re.compile(r'(\d+)\s*[-～~]\s*(\d+)\s*[：:：]\s*([A-Da-d对错正确错误是否]+)')),
    # 逐题答案: 1.C 2.B 3.A
    ('per_item', re.compile(r'(?:^|\n)\s*(\d+)\s*[.、．)）]\s*([A-Da-d对错正确错误是否]+)\s*(?=\d|$|\n)')),
]

# ============ 嵌入式答案模式（答案隐藏在详细解析末尾） ============
# 用于解析"故本题答案为D"、"故正确答案为C"等格式
# 优先级高于普通答案模式中的宽松匹配
EMBEDDED_ANSWER_PATTERNS = [
    # ---------- 判断题结论（最高优先级）----------
    # 真实事故：2019 深圳辅警《公安素质测试》判断题 81–90 的答案写作
    # 「故表述正确。」「故表述错误。」——既不含"答案"二字，也没有冒号，
    # 下面 12 条模式一个都匹配不上，于是退化成单字母兜底，
    # 从上一题遗留的「A项、B项错误，C项正确」里抓了 C/D/D/B 写进库里。
    # 必须放在最前：它们要求结论词位于**行尾**，避免把选择题解析中的
    # 中间描述（如"A项表述正确"）误当成整题答案。
    # 捕获组是必需的：抽取侧统一取 m.group(1) 作为答案。
    ('pan_jiao_wu', re.compile(
        r'(?:故|因此|所以|综上)?\s*(?:上述|该|此项|此|本)?\s*(?:表述|说法)\s*(?:是)?\s*'
        r'(错误|错)\s*[。．.！!]?\s*$', re.MULTILINE)),
    ('pan_jiao_dui', re.compile(
        r'(?:故|因此|所以|综上)?\s*(?:上述|该|此项|此|本)?\s*(?:表述|说法)\s*(?:是)?\s*'
        r'(正确|对)\s*[。．.！!]?\s*$', re.MULTILINE)),
    # 整行只有一个判定词（"正确。"/"错误"/"本题为判断题，正确"）
    ('pan_jiao_bare_wu', re.compile(
        r'^\s*(?:故|因此|所以|综上)?\s*(?:上述|该|此项|此|本)?\s*(?:表述|说法)?\s*(?:是)?\s*'
        r'(错误|错)\s*[。．.！!]?\s*$', re.MULTILINE)),
    ('pan_jiao_bare_dui', re.compile(
        r'^\s*(?:故|因此|所以|综上)?\s*(?:上述|该|此项|此|本)?\s*(?:表述|说法)?\s*(?:是)?\s*'
        r'(正确|对)\s*[。．.！!]?\s*$', re.MULTILINE)),
    # 故本题答案为D / 故本题答案选D
    ('gu_ben_ti', re.compile(r'故本题答案(?:为|选)\s*[：:：]?\s*([A-Da-d、，,;；\s·]+)')),
    # 故正确答案为C / 故正确答案是C
    ('gu_zheng_que', re.compile(r'故正确(?:的)?答案(?:为|是|选)\s*[：:：]?\s*([A-Da-d、，,;；\s·]+)')),
    # 故答案为B / 故答案选B
    ('gu_daan', re.compile(r'故答案(?:为|选)\s*[：:：]?\s*([A-Da-d、，,;；\s·]+)')),
    # 因此本题答案为A / 因此本题选A
    ('yin_ci_ben_ti', re.compile(r'因此本题答案(?:为|选)\s*[：:：]?\s*([A-Da-d、，,;；\s·]+)')),
    # 因此正确答案为D
    ('yin_ci_zheng_que', re.compile(r'因此正确(?:的)?答案(?:为|是|选)\s*[：:：]?\s*([A-Da-d、，,;；\s·]+)')),
    # 因此答案为C / 因此选C
    ('yin_ci_daan', re.compile(r'因此答案(?:为|选)\s*[：:：]?\s*([A-Da-d、，,;；\s·]+)')),
    # 本题答案为B / 本题选B
    ('ben_ti_daan', re.compile(r'本题答案(?:为|选)\s*[：:：]?\s*([A-Da-d、，,;；\s·]+)')),
    # 正确答案是A / 正确选项为C（无冒号版本）
    ('zheng_que_shi', re.compile(r'正确(?:答案|选项)(?:是|为|选)\s*[：:：]?\s*([A-Da-d、，,;；\s·]+)')),
    # 应选D / 应选择D
    ('ying_xuan', re.compile(r'应选(?:择)?\s*[：:：]?\s*([A-Da-d、，,;；\s·]+)')),
    # 答案为D。（句号结尾）
    ('daan_wei', re.compile(r'答案(?:为|是)\s*[：:：]?\s*([A-Da-d、，,;；\s·]+)\s*[。.]')),
]

# 判断题判定词（从解析结论直读"正确/错误"，用于无选项题）
# 真实事故：2019 深圳辅警卷判断题 81–90 没有任何选项，答案却被写成
# A/B/C/D —— 上游 CN_ANSWER_MAP 把"正确/错误"映射成 A/B，
# 下游又只接受纯字母，于是无选项题被塞进一个不可判分的假答案。
_JUDGE_VERDICT_PATTERNS = (
    (re.compile(r'(?:故|因此|所以|综上)[^。\n]{0,12}表述\s*(?:是)?\s*(错误|错)\s*[。．.！!]?\s*$',
                re.MULTILINE), '错误'),
    (re.compile(r'(?:故|因此|所以|综上)[^。\n]{0,12}表述\s*(?:是)?\s*(正确|对)\s*[。．.！!]?\s*$',
                re.MULTILINE), '正确'),
    (re.compile(r'(?:故|因此|所以|综上)[^。\n]{0,12}说法\s*(?:是)?\s*(错误|错)\s*[。．.！!]?\s*$',
                re.MULTILINE), '错误'),
    (re.compile(r'(?:故|因此|所以|综上)[^。\n]{0,12}说法\s*(?:是)?\s*(正确|对)\s*[。．.！!]?\s*$',
                re.MULTILINE), '正确'),
    # 整行只有判定词
    (re.compile(r'^\s*(?:故|因此|所以|综上)?\s*(?:上述|该|此项|此|本)?\s*'
                r'(?:表述|说法)?\s*(?:是)?\s*(错误|错)\s*[。．.！!]?\s*$',
                re.MULTILINE), '错误'),
    (re.compile(r'^\s*(?:故|因此|所以|综上)?\s*(?:上述|该|此项|此|本)?\s*'
                r'(?:表述|说法)?\s*(?:是)?\s*(正确|对)\s*[。．.！!]?\s*$',
                re.MULTILINE), '正确'),
    # "故正确答案为错误。" / "答案为正确" —— 同一份答案卷里两种写法并存
    # （2019 深圳辅警卷 81–84 用"故表述错误"，85–89 用"本题为判断题，故正确答案为错误"）
    (re.compile(r'(?:故|因此|所以|综上)?\s*(?:本题为判断题[，,]\s*)?'
                r'(?:本题)?\s*(?:正确)?答案\s*(?:为|是)\s*(错误|错)\s*[。．.！!]?\s*$',
                re.MULTILINE), '错误'),
    (re.compile(r'(?:故|因此|所以|综上)?\s*(?:本题为判断题[，,]\s*)?'
                r'(?:本题)?\s*(?:正确)?答案\s*(?:为|是)\s*(正确|对)\s*[。．.！!]?\s*$',
                re.MULTILINE), '正确'),
    # "本题为判断题，正确"（逗号直接跟判定词，无"答案"二字）
    (re.compile(r'本题为判断题\s*[，,]\s*(错误|错)\s*[。．.！!]?\s*$',
                re.MULTILINE), '错误'),
    (re.compile(r'本题为判断题\s*[，,]\s*(正确|对)\s*[。．.！!]?\s*$',
                re.MULTILINE), '正确'),
)


def judge_verdict_from_text(text: Any) -> str:
    """从解析正文提取判断题结论，返回 '正确' / '错误' / ''。

    必须取**最后一个**结论：解析里常先否定部分选项（如"A项错误"）再给总结论。
    """
    if not text:
        return ''
    s = str(text)
    verdict = ''
    for pat, v in _JUDGE_VERDICT_PATTERNS:
        for _m in pat.finditer(s):
            verdict = v
    return verdict


def block_accepts_letter_answer(block: Dict[str, Any]) -> bool:
    """该题块是否允许落 A/B/C/D 形式的答案。

    真实事故（2019 深圳辅警卷 81–90）：判断题没有 A/B 选项，却因
    「宽松重试」「增强纯序列匹配」「位置兜底匹配」三道兜底策略把字母灌了进去，
    产出 C/D/D/B 这类与题干无关的假答案 —— 不可判分，也会误导教师。

    判据只看**有没有选项**，不看题型名：
    - 有选项（>=2）→ 字母有意义。即便题型判成"判断题"（如
      "（ ）A.正确 B.错误 C.正确 D.错误"），答案也应当是字母。
    - 无选项 → 字母无意义。判断题只能落"正确/错误"，
      主观题只能留空交 need_review 复核，绝不允许猜字母。
    """
    return len(block.get('options') or []) >= 2


_ANSWER_REGION_HEAD_RE = re.compile(r'^[ \t]*(\d{1,3})\s*[、.．)）]')


def answer_region_for(text: str, q_num: int) -> str:
    """从答案文本中截取题号 q_num 所属的整段（到下一个题号标题为止）。

    用于无选项题（判断题）从解析结论直读"正确/错误" —— 这类题在答案
    文件里既没有"答案：C"也没有 A/B 选项，只有自然语言结论。
    """
    if not text:
        return ''
    lines = str(text).split('\n')
    start = None
    for i, ln in enumerate(lines):
        m = _ANSWER_REGION_HEAD_RE.match(ln)
        if m and int(m.group(1)) == q_num:
            start = i
            break
    if start is None:
        return ''
    end = len(lines)
    for j in range(start + 1, len(lines)):
        m = _ANSWER_REGION_HEAD_RE.match(lines[j])
        if m and int(m.group(1)) == q_num + 1:
            end = j
            break
    return '\n'.join(lines[start:end])


# 中文答案映射
CN_ANSWER_MAP = {
    '对': 'A', '正确': 'A', '是': 'A', '√': 'A',
    '错': 'B', '错误': 'B', '否': 'B', '×': 'B',
}

# 科目检测关键词（三级权重：core=5, high=3, normal=1）
# 设计原则：公专科目必须能从行测关键词中"突围"——核心词权重显著高于普通词
#
# 收敛说明（v3 方案 5.1）：
# 这是全仓**唯一一份**科目级关键词字典。科目名不再硬编码在检测逻辑里，
# 而是运行时从 question_subject 表读取（见 load_subject_keywords()），
# 本字典只提供「关键词分组」，键名仅作为与 DB 科目名对应的兜底基准。
SUBJECT_KEYWORDS = {
    '公专': {
        'core': ['公安专业', '公安基础知识', '警务实务', '公安专业知识', '警察执法',
                 '治安管理', '刑事侦查', '行政执法', '公安机关', '人民警察',
                 '公安专业考试', '人民警察基本素养', '警务技能', '公安业务',
                 '刑事犯罪', '治安处罚', '公安法学', '警察法', '人民警察法',
                 '公安基础', '基本警务能力', '职业素养'],
        'high': ['公安', '警务', '警察', '执法', '侦查', '治安', '刑事',
                 '犯罪', '刑罚', '拘留', '逮捕', '搜查', '盘查',
                 '警械', '武器', '巡逻', '交警', '消防', '户籍'],
        'normal': ['职业道德', '纪律', '廉洁', '勤务', '交通', '诉讼',
                   '证据', '宪法', '行政处罚', '刑事诉讼', '民事诉讼',
                   '治安管理处罚', '公安机关组织', '人民警察使用']
    },
    '申论': {
        'core': ['申论', '归纳概括', '综合分析', '提出对策', '应用文写作', '议论文写作',
                 '申论写作', '大作文', '小作文', '公文写作'],
        'high': ['概括', '分析', '对策', '建议', '方案', '措施', '公文', '公务员',
                 '材料', '给定资料', '根据材料', '结合材料'],
        'normal': ['论证', '论述', '评析', '通知', '报告', '请示',
                   '阐述', '说明', '评价', '评述', '为什么', '如何理解', '试述', '试析']
    },
    '行测': {
        'core': ['行测', '行政职业能力测验', '数量关系', '资料分析', '判断推理',
                 '言语理解', '常识判断', '逻辑填空', '片段阅读', '行测真题'],
        'high': ['数量', '资料', '判断', '推理', '言语', '常识', '类比', '定义',
                 '增长率', '百分比', '数学运算', '排列组合', '概率', '数列',
                 '图形推理', '逻辑判断'],
        'normal': ['逻辑', '类比', '增长率', '百分比', '数学运算', '排列组合', '概率', '数列',
                   '中心理解', '词语理解', '语句表达']
    },
}

# 关键词档位权重（与字典注释一致：core=5, high=3, normal=1）
SUBJECT_KEYWORD_WEIGHTS = {'core': 5, 'high': 3, 'normal': 1}
# 理论最大权重（最高档），用于置信度归一化
SUBJECT_MAX_KEYWORD_WEIGHT = 5
# 置信度阈值：低于该值的科目建议由调用方标 need_review（用户已确认 0.5）
SUBJECT_CONFIDENCE_THRESHOLD = 0.5


# ============ 文本标准化（去重用） ============

def normalize_text_for_comparison(text: str) -> str:
    """
    标准化文本用于相似度比较。
    - 去除所有空白字符（空格、换行、制表符等）
    - 全角字符转半角（字母、数字、标点）
    - 统一中文标点为半角
    - 转为小写
    """
    if not text:
        return ''

    # 去除所有空白
    text = re.sub(r'\s+', '', text)

    # 全角转半角 + 中文标点统一
    result = []
    for c in text:
        code = ord(c)
        # 全角字母/数字/符号 → 半角
        if 0xFF01 <= code <= 0xFF5E:
            result.append(chr(code - 0xFEE0))
        # 全角空格
        elif code == 0x3000:
            result.append(' ')
        # 中文标点统一化
        elif c in '、．':  # 、 ． → .
            result.append('.')
        elif c in '：':  # ： → :
            result.append(':')
        elif c in '（':  # （ → (
            result.append('(')
        elif c in '）':  # ） → )
            result.append(')')
        elif c in '【':  # 【 → [
            result.append('[')
        elif c in '】':  # 】 → ]
            result.append(']')
        elif c in '“”':  # "" → "
            result.append('"')
        else:
            result.append(c)

    return ''.join(result).lower()


def compute_text_similarity(text_a: str, text_b: str) -> float:
    """
    计算两段文本的相似度（使用 difflib.SequenceMatcher）。
    返回 0.0 ~ 1.0 之间的值。
    """
    if not text_a and not text_b:
        return 1.0
    if not text_a or not text_b:
        return 0.0

    # 对长文本截取前2000字符比较（性能优化）
    a = normalize_text_for_comparison(text_a[:2000])
    b = normalize_text_for_comparison(text_b[:2000])

    if not a or not b:
        return 0.0

    return SequenceMatcher(None, a, b).ratio()


# ============ 模糊去重 ============

# 去重阈值统一由文件顶部常量 DEDUP_SIMILARITY_THRESHOLD(0.70) 定义，此处不再重复声明。

# 选项结构相似度权重（占综合得分的30%）
OPTION_STRUCTURE_WEIGHT = 0.30
# 内容相似度权重（占70%）
CONTENT_SIMILARITY_WEIGHT = 0.70


def _normalize_answer(answer: str) -> str:
    """标准化答案格式：去空格、去标点、统一大写、全角→半角"""
    if not answer:
        return ''
    # 全角字母 → 半角
    result = []
    for c in str(answer):
        code = ord(c)
        if 0xFF21 <= code <= 0xFF3A:  # 全角大写 A-Z
            result.append(chr(code - 0xFEE0))
        elif 0xFF41 <= code <= 0xFF5A:  # 全角小写 a-z
            result.append(chr(code - 0xFEE0))
        else:
            result.append(c)
    answer = ''.join(result)
    # 去空格、标点
    answer = re.sub(r'[\s,，、;；.\-—/|\\]', '', answer)
    # 去中文修饰词
    answer = re.sub(r'[对正确错误是否√×①②③④⑤⑥⑦⑧⑨⑩]', '', answer)
    # 只保留字母和数字
    letters = re.sub(r'[^A-Za-z0-9]', '', answer)
    return letters.upper()


def canonical_answer(answer: str) -> str:
    """
    答案归一化（单一事实来源，供答案提取/题型判定/读路径兜底共用）。

    - 全角字母/数字/符号 → 半角
    - 中文判断词映射：对/正确/是/√ → A，错/错误/否/× → B（按长度降序替换，避免子串误命中）
    - 去分隔符/空白/标点，统一大写，仅保留 [A-Z0-9]

    例：'A、B、C' → 'ABC'；'A B' → 'AB'；'对' → 'A'；'错误' → 'B'；'正确' → 'A'。

    注意：本函数面向客观题（单选/多选/判断）的字母答案归一化；
    论述/写作题的自由文本答案不应经此处理（会丢失正文）。
    """
    if not answer:
        return ''
    s = str(answer)
    # 1. 全角 → 半角
    s = ''.join(chr(ord(c) - 0xFEE0) if 0xFF01 <= ord(c) <= 0xFF5E else c for c in s)
    # 2. 中文判断词 → 字母（长词优先，避免 '错' 先于 '错误' 命中）
    cn_map_sorted = sorted(CN_ANSWER_MAP.items(), key=lambda kv: len(kv[0]), reverse=True)
    for cn, letter in cn_map_sorted:
        s = s.replace(cn, letter)
    # 3. 仅保留字母与数字（同时去除分隔符/空白/标点/残余中文）
    s = re.sub(r'[^A-Za-z0-9]', '', s)
    return s.upper()


def _extract_options_structure(text: str) -> str:
    """
    从题目内容中提取选项结构指纹。
    返回标准化选项字符串，用于结构相似度比较。
    """
    if not text:
        return ''
    # 提取 A/B/C/D 选项标记和选项首字
    option_pattern = re.compile(r'(?:^|\n)\s*([A-D])\s*[.、．)）]\s*(.{0,20})', re.MULTILINE)
    matches = option_pattern.findall(text)
    if not matches:
        return ''
    # 构建结构指纹：A:xxx|B:xxx|C:xxx|D:xxx
    structure_parts = []
    for key, val in matches:
        # 标准化：去空白、取前10字符
        clean_val = re.sub(r'\s+', '', val)[:10]
        structure_parts.append(f"{key}:{clean_val}")
    return '|'.join(structure_parts)


def _compute_option_similarity(text_a: str, text_b: str) -> float:
    """计算两段文本的选项结构相似度"""
    struct_a = _extract_options_structure(text_a)
    struct_b = _extract_options_structure(text_b)
    if not struct_a and not struct_b:
        return 0.0  # 都没有选项，结构上无差别
    if not struct_a or not struct_b:
        return 0.0  # 一个有选项一个没有，结构不同
    return SequenceMatcher(None, struct_a, struct_b).ratio()


def _options_fingerprint(options) -> set:
    """把结构化选项归一化成可比较的内容集合（忽略 A/B/C/D 标签）。

    用于“共用题干、选项不同”的行测题去重判定：题干完全相同不等于同题，
    图形/资料分析常有多题共用同一句问法。
    """
    if not options:
        return set()
    if isinstance(options, str):
        try:
            options = json.loads(options)
        except (TypeError, ValueError):
            return set()
    if isinstance(options, dict):
        options = list(options.values())
    if not isinstance(options, (list, tuple)):
        return set()
    values = set()
    for item in options:
        if isinstance(item, dict):
            raw = item.get('value') or item.get('content') or item.get('text') or ''
        else:
            raw = item
        normalized = normalize_text_for_comparison(str(raw))
        if normalized:
            values.add(normalized)
    return values


def _options_conflict(options_a, options_b) -> bool:
    """两份选项内容集合是否明显不同（重合率 < 1/3）。"""
    set_a = _options_fingerprint(options_a)
    set_b = _options_fingerprint(options_b)
    if not set_a or not set_b:
        return False
    overlap = len(set_a & set_b) / max(len(set_a), len(set_b))
    return overlap < 0.34


def fuzzy_detect_duplicate(
    db_session,
    content: str,
    answer: str = '',
    subject_id: Optional[int] = None,
    threshold: float = DEDUP_SIMILARITY_THRESHOLD,
    options=None,
) -> Tuple[bool, Optional[Any], float]:
    """
    增强版模糊去重检测。

    增强策略（v2）：
    1. 精确答案匹配（快速路径）
    2. 跨科目候选集构建（不限 subject_id，全局去重）
    3. 复合相似度计算：内容70% + 选项结构30%
    4. 答案归一化硬约束：相似度达标 + 答案必须匹配 → 才算重复
    5. 答案匹配时降低阈值到0.65（答案相同则更可能是同一题的不同版本）

    参数：
    - db_session: SQLAlchemy Session
    - content: 题目内容（题干）
    - answer: 答案（可选，用于精确匹配和硬约束）
    - subject_id: 科目ID（可选，设为None则跨科目检查）
    - threshold: 相似度阈值，默认 0.70

    返回：
    - (is_duplicate, matched_question, best_similarity)
    """
    from ..models.models import QuestionBank

    if not content:
        return False, None, 0.0

    normalized_input = normalize_text_for_comparison(content)
    normalized_answer = _normalize_answer(answer)

    # 第1步：精确答案匹配（题干+答案完全相同）— 快速路径
    exact = None
    if answer:
        exact = db_session.query(QuestionBank).filter(
            QuestionBank.question_content == content,
            QuestionBank.answer == answer,
            QuestionBank.status != 0
        ).first()
    if not exact:
        exact = db_session.query(QuestionBank).filter(
            QuestionBank.question_content == content,
            QuestionBank.status != 0
        ).first()
    # 题干完全相同但选项内容明显不同 → 不是同一题。
    # 行测资料分析大量题目共用“能够从上述资料中推出的是：”这类问法，
    # 旧逻辑在此直接返回重复，导致 q120/q125 被静默丢弃（实测 2025 安徽行测少 2 题）。
    if exact and _options_conflict(options, exact.options):
        exact = None
    if exact:
        return True, exact, 1.0

    # 第2步：构建候选集（跨科目检查）
    query = db_session.query(QuestionBank).filter(QuestionBank.status != 0)

    # 前缀匹配缩小候选范围
    content_prefix = content[:20] if len(content) > 20 else content
    candidates = query.filter(
        QuestionBank.question_content.like(content_prefix[:10] + '%')
    ).limit(800).all()

    # 补充：答案匹配但前缀不同的候选（捕获改写后的同一题目）
    if normalized_answer and len(candidates) < 200:
        more = query.filter(
            ~QuestionBank.question_id.in_(
                [c.question_id for c in candidates]
            ) if candidates else True
        ).limit(500).all()
        # 答案预筛选：匹配才加入
        for q in more:
            if _normalize_answer(q.answer or '') == normalized_answer:
                candidates.append(q)

    if len(candidates) < 50 and not normalized_answer:
        more = query.filter(
            ~QuestionBank.question_id.in_(
                [c.question_id for c in candidates]
            ) if candidates else True
        ).limit(500).all()
        candidates.extend(more)

    if not candidates:
        return False, None, 0.0

    # 第3步：逐条比对（复合相似度 + 答案硬约束）
    best_match = None
    best_composite_score = 0.0

    for q in candidates:
        q_content = q.question_content or ''
        q_normalized = normalize_text_for_comparison(q_content)
        if not q_normalized:
            continue

        # 快速过滤：长度差异过大直接跳过
        if len(normalized_input) > 0 and len(q_normalized) > 0:
            len_ratio = min(len(normalized_input), len(q_normalized)) / \
                        max(len(normalized_input), len(q_normalized))
            if len_ratio < 0.35:  # 长度差超过65%
                continue

        # 计算内容相似度
        content_score = SequenceMatcher(None, normalized_input, q_normalized).ratio()

        # 计算选项结构相似度（仅当双方都有选项时）
        option_score = _compute_option_similarity(content, q_content)

        # 复合得分：内容70% + 选项结构30%
        composite = content_score * CONTENT_SIMILARITY_WEIGHT + \
                    option_score * OPTION_STRUCTURE_WEIGHT

        if composite > best_composite_score:
            best_composite_score = composite
            best_match = q

            # 答案硬约束检查
            q_answer_normalized = _normalize_answer(q.answer or '')

            # 情况A：双方都有答案 → 答案必须匹配 + 复合得分≥threshold
            if normalized_answer and q_answer_normalized:
                if normalized_answer == q_answer_normalized:
                    # 答案相同 → 降低阈值到0.65
                    effective_threshold = min(threshold, 0.65)
                    if composite >= effective_threshold:
                        break
                # 答案不同 → 不算重复，继续寻找
                else:
                    best_match = None
                    best_composite_score = 0.0
                    continue

            # 情况B：仅一方有答案 → 使用原始阈值（无答案硬约束）
            elif composite >= threshold:
                break

    # 最终判定
    if best_match is None:
        return False, None, 0.0

    # 有答案时：答案必须匹配才算重复
    if normalized_answer and best_match.answer:
        q_ans = _normalize_answer(best_match.answer)
        if q_ans and normalized_answer != q_ans:
            return False, None, best_composite_score

    # 答案相同 → 更宽松的阈值（0.65）
    effective_threshold = threshold
    if normalized_answer and _normalize_answer(best_match.answer or '') == normalized_answer:
        effective_threshold = min(threshold, 0.65)

    is_dup = best_composite_score >= effective_threshold
    return is_dup, best_match, best_composite_score


# ============ 题号提取 ============

@dataclass
class QuestionNumber:
    """题号信息"""
    number: int          # 题号数值
    format_type: str     # 格式类型（cn_di, num_dot, paren, bracket, num_close_paren, bare_num）
    position: int        # 在文本中的起始位置
    line_index: int      # 行号（0-based）


def extract_question_numbers(text: str, exclude_paren_bracket: bool = False,
                             monotonic: bool = False) -> List[QuestionNumber]:
    """
    从文本中提取所有题号。
    每个位置只取第一个命中的格式（按优先级）。
    包含近邻去重逻辑。

    exclude_paren_bracket=True 时禁用 paren/bracket 两种"括号题号"格式。
    用途：答案解析文档中，真实题号是行首"1、"（num_dot）格式，而解析正文里的
    "（1）指引作用（2）评价作用…"子项序号会被 paren 模式误判为题号，
    导致答案块切分错乱、解析串题丢失（真实案例：2016多省联考答案解析 119个题号
    中 19 个是误判的子项序号，导致 7 题解析缺失）。

    monotonic=True 时，题号须严格单调递增（后一个 > 前一个）。用于答案解析：
    解析正文里的枚举序号（如"5.丢失枪支不报"出现在第 27 题正文中）会被 num_dot
    误判为题号 5，破坏第 27 题的块边界（"故正确答案为D"被截断归入错误块）。
    标准试卷答案的题号必然单调递增，正文枚举必然违反单调性，据此可精准过滤。
    """
    if not text:
        return []

    lines = text.split('\n')
    results: List[QuestionNumber] = []
    recent_numbers: List[Tuple[int, int]] = []  # (number, line_index)

    for line_idx, line in enumerate(lines):
        best_match = None
        best_priority = len(QUESTION_NUMBER_PATTERNS)

        for priority, (fmt_name, pattern) in enumerate(QUESTION_NUMBER_PATTERNS):
            if exclude_paren_bracket and fmt_name in ('paren', 'bracket'):
                continue
            m = pattern.search(line)
            if m:
                num = int(m.group(1))
                # 过滤异常值（现实试卷题号≤999；同时排除1900-2100等年份噪声，
                # 否则正文"2016 江西招警…"会被误判为题号导致分块腰斩——
                # 真实案例：2016江西答案解析PDF因此从100%跌至52.6%）
                if num <= 0 or num > 999:
                    continue
                if best_match is None or priority < best_priority:
                    best_match = (num, fmt_name, m.start())
                    best_priority = priority

        if best_match is None:
            continue

        num, fmt_name, pos = best_match

        # 近邻去重：同一题号在附近行重复出现则跳过
        is_dup = False
        for rn, rl in recent_numbers[-5:]:
            if rn == num and (line_idx - rl) <= 2:
                is_dup = True
                break
        if is_dup:
            continue

        # monotonic 模式：题号须严格递增（后一个 > 前一个）。
        # 答案解析正文里的枚举序号（如"5.丢失枪支不报"出现在第27题中）违反递增性，过滤。
        if monotonic and results and num <= results[-1].number:
            continue

        results.append(QuestionNumber(
            number=num,
            format_type=fmt_name,
            position=pos,
            line_index=line_idx
        ))
        recent_numbers.append((num, line_idx))

    return results


# ============ 答案提取 ============

# ---- 高置信度答案声明（权威性优先，而非"位置最靠后优先"）----
#
# 背景（20 份真实语料实测出 17 处静默错答，3 类根因收敛于此）：
#   旧实现对所有答案模式一律取 matches[-1]（全文最后一个匹配）。
#   当 PDF 抽取把下一题的答案粘连进本块末尾时，末位恰好是"下一题的答案"；
#   当解析逐项点评 A/B/C/D 时，末位恰好是"最后一个干扰项字母"。
#
#   实例A（块边界滑动）2017多省联考题79：
#     块首 "## 79、正确答案是：C"   ← 本题权威声明
#     块尾 "…两抢犯罪数为12、正确答案是：B" ← 实为第80题（题号80在抽取中丢失）
#     旧逻辑取末位 → B（错）    新逻辑取块首 → C（对）
#
#   实例B（干扰项泄漏）2017国考题14：
#     "此题看似选D，因为…"（干扰项示范）… "故本题正确答案为C"（真答案）
#     旧逻辑取末位仍可能命中"看似选D" → D（错）
#
# 设计原则：**声明的权威性由"它是谁的声明"决定，不由"它出现在哪"决定。**
#   1) 题头声明（块首行，声明的就是本块这道题）—— 最高
#   2) 结论声明（"故正确答案为X"）—— 高，取最后一个且排除干扰项前缀
#   3) 其余原有模式 —— 保持原行为作为兜底，不改变既有解析结果
_BLOCK_HEADER_ANSWER_RE = re.compile(
    r'^\s*(?:#{1,6}\s*)?'
    r'(?:第\s*\d+\s*题|\d+\s*[、.．)）\]]\s*)?'   # 题号前缀可缺（题号可能已被上游剥离）
    r'(?:本题)?\s*(?:参考)?\s*(?:正确)?\s*答案'
    r'(?:是|为|选)?\s*[：:：]?\s*'
    r'([A-Da-d]{1,4})(?![A-Za-z])'
)

# 结论声明："故正确答案为C" / "因此本题选A"
_CONCLUSION_ANSWER_RE = re.compile(
    r'(?:故|因此|所以)\s*(?:本题|本问|该题)?\s*'
    r'(?:正确)?\s*(?:答案|选项)'
    r'(?:是|为|选)?\s*[：:：]?\s*'
    r'([A-Da-d]{1,4})(?![A-Za-z])'
)

# 干扰项提示前缀：紧贴答案字母前出现这些词时，该字母是"错误选项示范"而非答案
_DISTRACTOR_PREFIX_RE = re.compile(
    r'(?:看似|似选|似为|易选|易错|易误|误选|干扰|注意|而非|不是)\s*(?:选|为|是)?\s*$'
)


def _pick_conclusion_answer(full_text: str) -> Optional[str]:
    """从块内取最后一个"结论声明"作为答案，跳过干扰项前缀的假声明。

    返回归一化后的答案字母串；无有效结论声明时返回 None。
    """
    best = None
    for m in _CONCLUSION_ANSWER_RE.finditer(full_text):
        prefix = full_text[max(0, m.start() - 12):m.start()]
        if _DISTRACTOR_PREFIX_RE.search(prefix):
            continue  # "看似选D" 这类干扰项示范，跳过
        best = m
    if best is None:
        return None
    ans = canonical_answer(best.group(1))
    if ans and all(c in 'ABCD' for c in ans) and len(ans) <= 4:
        return ans
    return None


def extract_answer_from_lines(lines: List[str]) -> Dict[str, Optional[str]]:
    """
    从文本行中提取答案和解析。
    支持标准答案格式和嵌入式答案格式（如"故本题答案为D"）。

    答案优先级：题头权威声明 > 结论声明（排除干扰项） > 原有模式兜底。
    """
    full_text = '\n'.join(lines)

    # ===== 第零遍：题头权威声明（本块这道题的答案，优先级最高） =====
    # 只在块首行匹配。长度护栏：题头声明是一行短声明；
    # 若首行是长句（正文里顺带提到"答案是A"），则不算题头声明，交由后续结论判定。
    if lines:
        head = lines[0]
        if len(head.strip()) <= 40:
            mh = _BLOCK_HEADER_ANSWER_RE.match(head)
            if mh:
                raw = canonical_answer(mh.group(1))
                if raw and all(c in 'ABCD' for c in raw) and len(raw) <= 4:
                    # 解析 = 题头声明之后的剩余文本
                    rest = '\n'.join(lines[1:]).strip()
                    tail = head[mh.end():].strip()
                    if tail and len(tail) > 5:
                        rest = (tail + '\n' + rest).strip()
                    return {
                        'answer': raw,
                        'analysis': rest or None,
                        'format': 'block_header',
                    }

    # ===== 第零遍之三：行首字母答案（「N、X本题考查…」紧贴形态）=====
    # 公专答案 PDF 高频形态：答案字母紧贴题号，无「答案」标签。
    # 2024 国考解析 PDF 实测 99/100 题：剥题号后首行「X本题…」，X 即答案。
    # 若走结论声明，正文里「故X正确」可能与行首矛盾（19 题行首 D 曾被抓成 A），
    # 故本规则优先级高于结论声明。多选字母串（ACD）同吃。
    if lines:
        _first_line = lines[0].strip()
        _m_inline = re.match(r'^([A-Da-d]{1,4})(?=本题)', _first_line)
        if _m_inline:
            _raw = _m_inline.group(1).upper()
            if _raw and all(c in 'ABCD' for c in _raw) and len(_raw) <= 4:
                _rest = _first_line[_m_inline.end():].strip()
                _tail = '\n'.join(lines[1:]).strip()
                _parts = [p for p in (_rest, _tail) if p]
                return {
                    'answer': _raw,
                    'analysis': '\n'.join(_parts) or None,
                    'format': 'inline_letter',
                }

    # ===== 第零遍之二：结论声明（排除干扰项前缀） =====
    # 放在原有模式之前：逐项点评型解析里，"故正确答案为X"才是权威结论。
    concl = _pick_conclusion_answer(full_text)
    if concl:
        return {
            'answer': concl,
            'analysis': full_text,
            'format': 'conclusion',
        }

    # ===== 第零遍之四：「故X正确」宽松结论兜底（无「答案」二字的结论形态）=====
    # 2024 国考 81 题类：题号后无答案字母（「81.本题考查…」），答案藏在文末结论
    # 「故BC错误，D正确」。取块内最后一个「故/因此/所以…X正确」；
    # 「A项正确」无「故」前缀、「故表述正确」无字母，均不会误匹配。
    # ★ 「正\s*确」容忍 PDF 提取换行切断（实测「D正\n确」）。
    _concl_matches = list(re.finditer(
        r'(?:故|因此|所以)[^。\n]{0,30}?([A-Da-d]{1,4})\s*正\s*确', full_text))
    if _concl_matches:
        _raw2 = _concl_matches[-1].group(1).upper()
        if _raw2 and all(c in 'ABCD' for c in _raw2) and len(_raw2) <= 4:
            return {
                'answer': _raw2,
                'analysis': full_text,
                'format': 'conclusion_gu_x',
            }

    # ===== 第一遍：标准答案格式 =====
    for fmt_name, pattern in ANSWER_PATTERNS:
        if fmt_name == 'range' or fmt_name == 'per_item':
            continue  # 这两个由专门的解析函数处理
        # 修复：取最后一个匹配，避免题干中"答案：A"干扰
        matches = list(pattern.finditer(full_text))
        if matches:
            m = matches[-1]
            # 归一化答案：A、B、C → ABC；对/正确 → A；错/错误 → B
            raw_answer = canonical_answer(m.group(1))

            # 提取解析（答案标记之后的文本）
            analysis_parts = []
            answer_end = m.end()
            remaining = full_text[answer_end:].strip()
            remaining = re.sub(r'^[。．.、，,；;：:]+', '', remaining).strip()
            if remaining and len(remaining) > 5:
                # 截取到下一个答案标记或题号之前
                next_break = re.search(r'(?:[【《<\[【]?\s*答\s*案|^\s*\d+\s*[.、．])',
                                       remaining, re.MULTILINE)
                if next_break:
                    remaining = remaining[:next_break.start()]
                analysis_parts.append(remaining.strip())

            return {
                'answer': raw_answer,
                'analysis': '\n'.join(analysis_parts) if analysis_parts else None,
                'format': fmt_name,
            }

    # ===== 第二遍：嵌入式答案格式（"故本题答案为D"等） =====
    for fmt_name, pattern in EMBEDDED_ANSWER_PATTERNS:
        # 从末尾开始搜索（嵌入式答案通常在文本块末尾附近）
        matches = list(pattern.finditer(full_text))
        if matches:
            # 取最后一个匹配（最接近末尾的答案）
            m = matches[-1]
            raw_answer = canonical_answer(m.group(1))
            # 修复：支持多字母答案（如 ABCD），不再仅限单字母
            if raw_answer and all(c in 'ABCD' for c in raw_answer) and len(raw_answer) <= 4:
                # 整个文本块作为解析
                return {
                    'answer': raw_answer,
                    'analysis': full_text,
                    'format': f'embedded_{fmt_name}',
                }

    # 题号已剥离、首行只剩孤立字母 + 后续解析正文（无标签形态：1.D 换行解析）
    if lines and len(lines) > 1:
        first = lines[0].strip()
        if re.match(r'^[A-Da-d]{1,4}$', first):
            rest = '\n'.join(lines[1:]).strip()
            if rest:
                return {'answer': first.upper(), 'analysis': rest, 'format': 'header_letter_analysis'}

    # 兜底：最后一行如果是孤立的大写字母串，视为答案
    for line in reversed(lines):
        stripped = line.strip()
        # 修复：加 + 量词，支持多字母答案（如 ABCD）
        if re.match(r'^[A-Da-d]+$', stripped):
            return {'answer': stripped.upper(), 'analysis': None, 'format': 'standalone_letter'}

    return {}


def parse_answer_sequence(text: str) -> Dict[int, Dict[str, Optional[str]]]:
    """
    解析连续答案序列（无题号的纯答案列表）。
    支持3种模式：
    1. 范围模式: 1-5: ABCCD
    2. 逐题模式: 1.C 2.B 3.A
    3. 纯序列模式: A B C D A B C D（按位置从1开始编号）

    返回 {题号: {'answer': 'A', 'analysis': None}}
    """
    result: Dict[int, Dict[str, Optional[str]]] = {}

    # 模式1: 范围模式 1-5: ABCCD
    range_pattern = re.compile(r'(\d+)\s*[-～~]\s*(\d+)\s*[：:：]\s*([A-Da-d对错正确错误是否]+)')
    for m in range_pattern.finditer(text):
        start = int(m.group(1))
        end = int(m.group(2))
        answers = m.group(3)
        for i, ch in enumerate(answers):
            num = start + i
            if num > end:
                break
            ans = ch.upper()
            if ans in CN_ANSWER_MAP:
                ans = CN_ANSWER_MAP[ans]
            if all(c in "ABCD" for c in str(ans)):
                result[num] = {'answer': ans, 'analysis': None}

    if result:
        return result

    # 模式2: 逐题模式 1.C 2.B 3.A
    per_item_pattern = re.compile(
        r'(?:^|\n)\s*(\d+)\s*[.、．)）]\s*([A-Da-d对错正确错误是否])\s*(?=\d|$|\n)'
    )
    for m in per_item_pattern.finditer(text):
        num = int(m.group(1))
        ans = m.group(2).upper()
        if ans in CN_ANSWER_MAP:
            ans = CN_ANSWER_MAP[ans]
        if all(c in "ABCD" for c in str(ans)):
            result[num] = {'answer': ans, 'analysis': None}

    if result:
        return result

    # 模式3: 纯序列 A B C D A B C D（连续字母）
    pure_pattern = re.compile(r'^[\s\n]*([A-Da-d对错正确错误是否]+)[\s\n]*$')
    m = pure_pattern.match(text.strip())
    if m:
        answers = m.group(1)
        for i, ch in enumerate(answers):
            num = i + 1
            ans = ch.upper()
            if ans in CN_ANSWER_MAP:
                ans = CN_ANSWER_MAP[ans]
            if all(c in "ABCD" for c in str(ans)):
                result[num] = {'answer': ans, 'analysis': None}

    # 模式4: 增强纯序列匹配（处理空格/逗号/换行/中文答案等分隔格式）
    if not result:
        # 传入题目数=0让函数不校验数量（纯序列模式不需要数量校验）
        result = _match_pure_sequence_enhanced(text, 0)
        # 如果按数量校验增强版没匹配到，放宽条件再试
        if not result:
            result = _match_pure_sequence_enhanced(text, 999)

    return result


def _extract_answer_anchor_numbers(text: str) -> List[QuestionNumber]:
    """提取「N. 正确答案」锚点题号（D 修复：行测答案卷的权威题号形态）。

    答案解析正文里「数字.」引用（如 780.）会被 num_dot 误判为题号，
    而「N. 正确答案：」锚点是答案卷的权威题号，不受正文干扰。
    """
    results: List[QuestionNumber] = []
    for m in re.finditer(r'(?m)^\s*(\d{1,3})\s*[.．、]\s*正确答案[：:]?', text):
        num = int(m.group(1))
        if 0 < num <= 999:
            results.append(QuestionNumber(
                number=num, format_type='num_dot',
                position=m.start(), line_index=text.count('\n', 0, m.start())))
    return results


def parse_answer_text_to_map(text: str) -> Dict[int, Dict[str, Optional[str]]]:
    """
    将答案文本解析为题号→答案的映射（主要策略）。

    流程：
    1. 提取题号位置（排除括号题号，避免解析正文"（1）（2）"子项序号误判）
    2. 按题号切分文本块
    3. 从每个文本块中提取答案和解析
    """
    numbers = extract_question_numbers(text, exclude_paren_bracket=True, monotonic=True)

    if not numbers:
        # 无题号时尝试连续序列解析
        return parse_answer_sequence(text)

    # D 修复：答案锚点题号优先（「101. 正确答案：」形态）。
    # 行测答案 PDF 解析正文含大量「数字.」引用（实测 780 等），num_dot 误判后
    # 单调性过滤把末尾真实题号（101-110）误伤——锚点形态是答案卷的权威题号。
    _anchor_nums = _extract_answer_anchor_numbers(text)
    if len(_anchor_nums) >= 10 and len(_anchor_nums) >= len(numbers) * 0.8:
        numbers = _anchor_nums

    lines = text.split('\n')
    result: Dict[int, Dict[str, Optional[str]]] = {}
    seen = set()

    for i, qn in enumerate(numbers):
        # 确定该题号的文本范围
        start_line = qn.line_index
        if i + 1 < len(numbers):
            end_line = numbers[i + 1].line_index
        else:
            end_line = len(lines)

        # 提取该题号的文本块（去掉题号行首的题号前缀）
        block_lines = lines[start_line:end_line]
        if block_lines:
            # 去掉第一行的题号前缀
            first_line = block_lines[0]
            cleaned = re.sub(r'^(第\s*\d+\s*题|\d+\s*[.、．)）\]】])', '', first_line).strip()
            if cleaned:
                block_lines[0] = cleaned
            else:
                block_lines = block_lines[1:]  # 首行只有题号，去掉整行

        extracted = extract_answer_from_lines(block_lines)
        if extracted and extracted.get('answer'):
            result[qn.number] = {
                'answer': extracted['answer'],
                'analysis': extracted.get('analysis'),
            }
            seen.add(qn.number)

    # 如果按题号分段没提取到答案，尝试宽松正则匹配整个文本
    if not result:
        loose_pattern = re.compile(
            r'(?:^|\n)\s*(\d+)\s*[.、．)）\]】]\s*([A-Da-d对错正确错误是否]+)',
            re.MULTILINE
        )
        for m in loose_pattern.finditer(text):
            num = int(m.group(1))
            ans = m.group(2).strip().upper()
            if ans in CN_ANSWER_MAP:
                ans = CN_ANSWER_MAP[ans]
            if ans and all(c in "ABCD" for c in str(ans)) and num not in seen:
                result[num] = {'answer': ans, 'analysis': None}
                seen.add(num)

    return result


# ============ 题目结构提取 ============

# 材料头行正则：X、请根据以下[情境/情景材料、资料、文章、图表]，回答Y-Z题
# 变体覆盖（18 份真实语料实测）：
#   "五、根据以下情境材料，回答86-89题。"     情境材料（原生支持）
#   "三、根据以下情景材料，回答78-81题。"     情景材料（首版遗漏 -> 4 题污染）
#   "八、请根据以下情景材料，回答90-93题。"  "请"前缀（首版遗漏）
#   "根据以下情境资料，回答71-73题。"         无中文数字章节号
# 关键：不用 $ 锚定 —— 实际语料中材料头常与材料正文挤在同一行
#（"...正确的有（ ）⏎三、根据以下情景材料，回答78-81题。2015年10月4日，某铁路局…"），
# 首版 $ 锚定要求独占一行，导致同行形态 100% 漏剥离。
_MATERIAL_HEAD_RE = re.compile(
    r'(?:^|\n)[ \t]*(?:[一二三四五六七八九十]+[ \t]*[、，．][ \t]*)?'
    r'(?:请)?(?:根据|阅读)(?:以下|下面)'
    r'(?:情境|情景)?(?:材料|资料|文章|图表|内容|案例)?'
    r'[^\n]{0,20}?回答[ \t]*(?:第)?\s*(\d+)[ \t]*\\?[-～~—－至][ \t]*(\d+)[ \t]*题'
)

# 题号行 / 选项行 / 图片标记行（用于判定材料正文边界）
_BOUNDARY_RE = re.compile(
    r'^(?:\d+\s*[.、．)）\]】]|[A-D]\s*[.、．)）]|\[IMAGE:)')

# ============ P2：分节指令段（题型说明段）识别 ============
# 真实语料实测（30 份 docx / 2899 题块，污染 20 道 = 0.7%）：
#   "二、多项选择题。请从每题的四个备选答案中，选出两个或两个以上的正确答案，多选、少选、错选均不得分。"
#   "三、情景分析题，根据给出的情境材料做出分析，按照提问要求选择正确答案。每题所设选项中至少有一个正确答案…"
#   "三、判断题。判断下列说法的正误。"
#   "二、多项选择题。按照提问选择正确答案，多选、少选、错选或不选均不得分。"
# 分节指令段与 _MATERIAL_HEAD_RE 认的"材料头"是两种东西：
#   材料头     → 后面接"回答 N-M 题"，指向具体题号区间
#   分节指令段 → 后面接"答题说明"，只是换题型的过渡语
# 历史实现只认前者，导致分节指令段整体粘连到上一题题干尾部，
# 并把下一节的首题材料一起吞掉（判断题整节消失由此而来）。
# 关键：同样不用 $ 锚定 —— 实际语料常与上一题的题干/图片挤在同一行。
_SECTION_TYPE_WORDS = (
    r'单项选择题|多项选择题|不定项选择题|不定项选择|单项选择|多项选择|'
    r'案例分析题|情景分析题|选择题|判断题|简述题|简答题|论述题|写作题|材料题|'
    r'常识判断|数量关系|言语理解与表达|言语理解|判断推理|资料分析|科学推理|'
    r'政治理论|知觉速度与准确性'
)
_SECTION_DIRECTIVE_RE = re.compile(
    r'[一二三四五六七八九十]{1,3}\s*[、，．.]\s*'
    r'(?:' + _SECTION_TYPE_WORDS + r')'
    r'\s*[。．.、，]'
    r'[^\n]{0,150}?'
    r'(?:不得分|不评分|不扣分|判断下列|请选择|回答下列|按要求|最恰当|中选择|选择填'
    r'|迅速|计算|根据题目要求|在这部分|根据题目|从每题)'  # 行测分节指令句式（B 修复）
)


# 题号前缀（第N题 / 12. / 12、/ 12））——供 extract_question_blocks 去首行题号用
_QNUM_PREFIX_RE = re.compile(r'^(?:第\s*\d+\s*题|\d+\s*[.、．)）\]】])\s*')


def _find_section_directive(line: str):
    """在一行文本中定位分节指令段。返回 (起始下标, 结束下标, 匹配文本) 或 None。

    只认「中文数字序号 + 题型名 + 答题说明」的完整形态，避免把题干里
    正常出现的"一、""二、"列举误判成分节标记。

    必须同时给出**结束下标**：分节指令独占一行时，整行都该丢弃；
    与材料同行时，只有 end 之后的部分才是节首材料。用起始下标切会把
    指令本身回吐给下一题（等于污染搬家，没解决）。
    """
    m = _SECTION_DIRECTIVE_RE.search(line)
    if m:
        return m.start(), m.end(), m.group(0)
    return None


# 分节声明题型 → 标准题型名。
# 用于给"无选项题"提供题型依据：判断题在真题里常以"陈述句 +（  ）"呈现，
# 本身没有任何选项，若只看题块结构必然落到"简答题"兜底分支。
# 真实事故：2019 深圳辅警《公安素质测试》卷三、每题所设选项中至少有两个正确答案…／三、判断题。判断下列说法的正误。
# 第 81–90 题是标准判断题，却因 0 选项被判成"简答题"，随后答案抽取抓不到
# "故表述正确/错误"这种文字结论，退化成单字母兜底，被填入 C/D/D/B 假答案。
_SECTION_TYPE_MAP = (
    ('单项选择题', '单选题'),
    ('单项选择', '单选题'),
    ('多项选择题', '多选题'),
    ('不定项选择题', '多选题'),
    ('不定项选择', '多选题'),
    ('多项选择', '多选题'),
    ('判断题', '判断题'),
    ('案例分析题', '案例分析题'),
    ('情景分析题', '情景分析题'),
    ('简述题', '简答题'),
    ('简答题', '简答题'),
    ('论述题', '论述题'),
    ('写作题', '写作题'),
    ('材料题', '材料题'),
)


def _section_type_of(text: str) -> str:
    """从分节指令文本解析其声明的题型；未声明任何题型返回 ''。"""
    if not text:
        return ''
    for kw, ty in _SECTION_TYPE_MAP:
        if kw in text:
            return ty
    return ''


def _build_section_index(lines: List[str]) -> List[Tuple[int, str]]:
    """预扫描全部分节指令，返回按行号升序的 [(行号, 题型)]。

    必须在题块循环**之前**建好：分节标题行本身会被 P2 的
    _strip_trailing_material 从上一题尾部剥离掉，循环内已无从取到。
    """
    marks: List[Tuple[int, str]] = []
    for i, ln in enumerate(lines):
        hit = _find_section_directive(ln)
        if not hit:
            continue
        ty = _section_type_of(hit[2])
        if ty:
            marks.append((i, ty))
    return marks


def _section_type_at(marks: List[Tuple[int, str]], line_idx: int) -> str:
    """取行号 line_idx 之前最近一次分节声明的题型；无则返回 ''。"""
    ty = ''
    for idx, t in marks:
        if idx < line_idx:
            ty = t
        else:
            break
    return ty


def _count_stem_lines(text: str) -> int:
    """统计「题干尾候选」行数——以（ ）/（ ）。结尾的行（无题号文档的题干锚点）。"""
    cnt = 0
    for line in (text or '').split('\n'):
        if re.search(r'[（(]\s*[）)]\s*[。．.]?\s*$', line.strip()):
            cnt += 1
    return cnt


def _extract_blocks_unnumbered(text: str) -> List[Dict[str, Any]]:
    """A 修复：无题号/混合题号文档的自适应切分与解析。

    锚点结构（2021 江苏卷实测）：题干尾行（「（ ）。」）→ 枚举行（①-⑤）→
    选项行组（A-D，可能跨行内联）→ 下一题题干头。
    切块后复用与主流程相同的后处理（选项提取/题型/答案/可疑标记）。
    """
    lines = text.split('\n')
    chunks: List[List[str]] = []
    cur: List[str] = []
    has_opt = False
    for line in lines:
        s = line.strip()
        if not s:
            cur.append(line)
            continue
        # 选项行（含 A-D 标记，且非题干尾行）
        if re.search(r'[A-D]\s*[.、．)）]', s) and not re.search(r'[（(]\s*[）)]', s):
            cur.append(line)
            has_opt = True
            continue
        # 枚举行（①-⑫）
        if re.match(r'^[①②③④⑤⑥⑦⑧⑨⑩⑪⑫]', s):
            cur.append(line)
            continue
        # 括号行（题干尾折行）
        if re.match(r'^[（(]', s):
            cur.append(line)
            continue
        # 普通文本行：若当前块已有选项，则收块开新块（这是下一题题干头）
        if has_opt:
            chunks.append(cur)
            cur = [line]
            has_opt = False
        else:
            cur.append(line)
    if cur and any(x.strip() for x in cur):
        chunks.append(cur)

    # 无题号兜底只对"有结构信号"的文档生效：选项标记(A-D)、枚举行(①-⑫)或括号折行。
    # 为什么加：整段说明文字（既无选项也无枚举）原先会被切成 1 个题块，导入后变成 1 道幽灵题；
    # 0 题文档应当解析出 0 个块（test_gongzhuan_regression 已固化为回归用例）。
    if not (
        re.search(r'[A-D]\s*[.、．)）]', text)
        or re.search(r'[①②③④⑤⑥⑦⑧⑨⑩⑪⑫]', text)
        or re.search(r'^[（(]', text, re.M)
    ):
        return []

    blocks: List[Dict[str, Any]] = []
    for idx, chunk in enumerate(chunks):
        block_lines = list(chunk)
        content_text = '\n'.join(block_lines).strip()
        if len(content_text) < 5:
            continue
        options = _extract_options(block_lines)
        if len(options) < 4:
            existing_keys = {o['key'] for o in options if isinstance(o, dict)}
            fallback_re = re.compile(
                r'(?:^|\n)\s*([A-D])\s*[.、．)）]\s*(.+?)(?=\n\s*[A-D]\s*[.、．)）]|\n\n|\n(?:[A-D]\s*[.、．)）])|$)',
                re.DOTALL)
            for fm in fallback_re.finditer(content_text):
                k, v = fm.group(1), fm.group(2).strip()
                if k in {'A', 'B', 'C', 'D'} and k not in existing_keys and len(v) > 1:
                    v = re.sub(r'\s*[A-D]\s*[.、．)）]\s*.+$', '', v, flags=re.DOTALL).strip()
                    if v:
                        options.append({'key': k, 'value': v})
                        existing_keys.add(k)
                        if len(options) >= 4:
                            break
        # 移除题干中的选项行文本（位置索引）
        for line in block_lines:
            if re.match(r'^[A-D]\s*[.、．)）]', line.strip()):
                i_pos = content_text.find(line)
                if i_pos >= 0:
                    content_text = content_text[:i_pos] + content_text[i_pos + len(line):]
        content_text = re.sub(r'[\[（(]\s*(?:单选|多选|不定项)\s*[\]）)]', '', content_text)
        content_text = re.sub(r'\n{3,}', '\n\n', content_text).strip()
        extracted = extract_answer_from_lines(block_lines)
        answer = extracted.get('answer') if extracted else None
        analysis = extracted.get('analysis') if extracted else None
        qtype, type_confidence = _detect_question_type(content_text, options, answer or '', '')
        blocks.append({
            'question_number': idx + 1,
            'content': content_text,
            'options': options,
            'answer': answer,
            'analysis': analysis,
            'question_type': qtype,
            'type_confidence': type_confidence,
            'format': 'unnumbered',
        })
    return _mark_and_split_suspected(blocks)


def _strip_unmarked_material(lines: List[str]) -> Tuple[List[str], List[str]]:
    """C 修复：剥离「无标记材料」——材料头与分节指令都没命中时兜底。

    真实事故（2017 公安院校联考）：85-88 题组的材料没有任何「回答第X-Y题」
    标记，直接出现在上一题（84）选项之后，被黏进 84 题题干。

    判据（三重护栏，保守）：
      1. 本题选项已齐全（≥2 个选项行）——材料只可能出现在选项之后；
      2. 选项行之后、下一个题号/选项行之前，连续非空文本行 ≥ 3 行；
      3. 该段不得以「答案/解析/参考答案」开头（防误剥题目自带答案解析）。

    不满足任一条件则原样返回（零行为变化）。
    """
    opt_marks = 0
    last_opt = -1
    for i, ln in enumerate(lines):
        s = ln.strip()
        if re.match(r'^\s*[A-H]\s*[.、．)）]', s):
            # 独立选项行或单行内联多选项（「A、x    B、y    C、z    D、w」），
            # 按标记数统计：4 个标记 = 选项齐全
            opt_marks += len(re.findall(r'[A-H]\s*[.、．)）]', s))
            last_opt = i
    if opt_marks < 2 or last_opt < 0 or last_opt >= len(lines) - 1:
        return lines, []

    boundary = len(lines)
    for idx in range(last_opt + 1, len(lines)):
        s = lines[idx].strip()
        if not s:
            continue
        if re.match(r'^\s*\d+\s*[.、．)）\]】]', s):
            boundary = idx
            break
        if re.match(r'^\s*[A-H]\s*[.、．)）]', s):
            boundary = idx
            break
        if re.match(r'^(?:【|\[)?\s*(?:参考答案|答案|解析)', s):
            boundary = idx
            break

    content = [ln for ln in lines[last_opt + 1:boundary] if ln.strip()]
    # 阈值：≥3 行，或单行长文本 ≥60 字（材料常被 docx/pdf 提取压成 1 行）
    if len(content) < 3 and sum(len(x) for x in content) < 60:
        return lines, []
    return lines[:last_opt + 1], content


def _strip_trailing_material(lines: List[str]) -> Tuple[List[str], List[str], str]:
    """剥离题干块尾部粘连的「材料头」与「分节指令段」（分节残留）。

    返回 (保留的行, 溢出行, 溢出类型)：
    - 保留的行：属于本题的行
    - 溢出行：材料头/无标记材料之后的正文，或分节指令段之后的"节首材料"
    - 溢出类型：'material' 表示溢出行是共享材料，P3-2 起落到 material_text，
      不再拼回下一题 content；'section' 表示它属于**下一节的第一题**，
      必须按原行为回吐给下一题块，否则下一题题干残缺
      （"判断题整节消失"与"下一节首题只剩选项没有题干"的成因）。

    真实案例 1（材料头）：第85题尾部混入"五、根据以下情境材料，回答86-89题。新生派出所位于老城区…"
    真实案例 2（分节指令）：第70题尾部混入"三、情景分析题，…（一）下图为甲县公安局的机构设置图。[IMAGE]"

    注意：仅剥离"位于块中后部"的分节标记（其前已有本题题干内容），
    保护复合题/题组题自身的开头材料句。
    """
    if not lines:
        return lines, [], ''

    # ---- 定位首个分节标记（材料头 或 分节指令段），跳过首行（首行是题号行）----
    cut_idx = None      # 该行从 cut_char 起全部剥离
    cut_char = None
    cut_end = None      # 指令行保留 [cut_end:] 部分（同行材料）
    cut_kind = 'section'
    for i in range(1, len(lines)):
        m = _MATERIAL_HEAD_RE.search(lines[i])
        if m:
            cut_idx = i
            cut_char = m.start() + (1 if m.group(0).startswith('\n') else 0)
            # 材料头：整行剩余部分视为材料正文
            cut_end = cut_char
            cut_kind = 'material'
            break
        hit = _find_section_directive(lines[i])
        if hit:
            cut_idx, cut_char, cut_end = i, hit[0], hit[1]
            break
    if cut_idx is None:
        # C 修复：无标记材料启发式剥离（材料头/分节指令未命中时）
        keep, spill = _strip_unmarked_material(lines)
        return keep, spill, ('material' if spill else '')

    keep = list(lines[:cut_idx])
    prefix = lines[cut_idx][:cut_char].rstrip()
    if prefix:
        keep.append(prefix)

    # ---- 从分节标记之后收集"节首材料" ----
    # 注意：块的右边界已由「下一题题号所在行」限定，因此分节指令之后的**所有**
    # 内容（含 [IMAGE:...] 与选项行）都属于下一节的首题，全部回吐。
    # 早期版本在 [IMAGE: 处 break，会把下一节首题的共享材料图直接丢掉。
    spill: List[str] = []
    tail = lines[cut_idx][cut_end:].strip()
    # 指令正则的 [^\n]{0,150}? 会在最后一个关键词处收尾，行尾常剩一个句号
    # 之类的孤立标点，它是指令的一部分而非节首材料，去掉。
    if tail and not re.fullmatch(r'[\s。，、；：,.;:!?！？]+', tail):
        spill.append(tail)
    spill.extend(lines[cut_idx + 1:])

    # 去掉溢出行首尾空行
    while spill and not spill[0].strip():
        spill.pop(0)
    while spill and not spill[-1].strip():
        spill.pop()
    return keep, spill, (cut_kind if spill else '')


# ==================== 申论（Essay / 主观题）解析 ====================
# 设计约束（2026-10-01）：
#  1) 本段只做"增量"：新增函数 + 在 extract_question_blocks 入口加一个分支。
#     原有选择题切分逻辑（extract_question_numbers / monotonic / P2 回吐等）
#     一行都不改，确保公专/行测回归不受影响。
#  2) 非申论文档一律返回 None，走原路径 —— 这是行测/公测零影响的保证。
#  3) 申论文法实测要点（详见 .omo/plans/shenlun-import-precision-v4.md §2.5）：
#     · 安徽/多省联考卷：题号 = 半角 "1."；要求子项 = 全角 "（1）"
#     · 国考卷：题号 = 全角 "（1）"；要求子项同为全角，靠"含分值"区分
#     所以必须先判定题号样式，再决定切题正则。
#  4) 答案文档（分离型）自带完整题干 + 要求，可与题目文档做三方交叉校验；
#     校验不通过时 blocked=True，绝不"就近填充"，避免配对错位。

_ESSAY_SCORE_RE = re.compile(r'[（(]\s*(\d{1,3})\s*分\s*[）)]')
_ESSAY_REQ_LINE_RE = re.compile(r'^[ \t　]*[（(]\s*\d{1,2}\s*[）)]')
_ESSAY_REQ_MARK = '要求'
_ESSAY_ANS_ALONE_RE = re.compile(r'^[ \t　]*(?:[一二三四五六七八九十]+\s*、\s*)?参考答案[ \t　]*[:：]?[ \t　]*$', re.M)
_ESSAY_ANS_INLINE_RE = re.compile(r'参考答案[ \t　]*[:：](?!说明)')
# 答案区「段头」：一、（15 分）—— 2022 国考行政执法卷等用「中文序号 + 分值」标出每题答案起点。
# 必须与「参考答案」锚点区分：前者只切分段（cur=[]），后者才把整段正文纳入答案。
_ESSAY_ANS_SEG_RE = re.compile(
    r'^[ \t　]*[一二三四五六七八九十]{1,3}[ \t　]*[、.．]?[ \t　]*[（(][ \t　]*\d{1,3}[ \t　]*分[ \t　]*[）)]'
)


# 解析标记（同一段内「答案」与「解析」的分界，**不是**段起点）
# 全语料实测：127 份有答案区的文档中，94% 靠 `参考答案说明` 分隔，6% 无分隔。
_ESSAY_ANALYSIS_MARK_RE = re.compile(
    r'^[ \t　]*[【\[]?\s*(?:参考答案说明|答案说明|答案解析|试题解析|解析|思路方面|总体思路|'
    r'答题思路|思路分析|文章分析|范文分析|范文点评|答案分析|作答分析|参考解析|解析说明)'
    r'\s*[】\]]?\s*[：:]?'
)
# 「审题及答题思路」在双段式版式里属于**答案区开头的审题分析**，
# 后面紧跟的【参考答案】才是答案主体 —— 它不是段级解析标记，
# 若当解析分界会把答案主体整段落进 analysis（实测 Q3/Q4/Q5 串题即由此而来）。
_ESSAY_AUDIT_MARK_RE = re.compile(
    r'^[ \t　]*[【\[]?\s*(?:审题及答题思路|审题思路|审题分析)\s*[】\]]?\s*[：:]?')


def _essay_is_analysis_mark(ls: str) -> bool:
    """该行是否「解析起始标记」—— 归入 analysis，且**绝不能**当作段起点。

    ⚠️ 真实回归（实测 2019 国考省级卷 line 203/328/353）：`参考答案说明：…`
    被误当成新的答案段起点 → 一段答案被切成多段 → 尾段数与题目数不等 →
    整份卷误报 `answer_block_count_mismatch`，同时造成答案/解析内容互相吞并。
    """
    return bool(_ESSAY_ANALYSIS_MARK_RE.match(ls))


# 段起点：必须容忍 `【参考答案】` 的方括号包装。
# 实测 2019 国考省级卷 line 303 是 `2、【参考答案】`，line 328/353 是 `【参考答案】`，
# 旧正则只认裸 `参考答案` → 第 2 段起点漏识别 → 尾段 5 段只切出 4 段 →
# 第 2 题答案被并进第 1 段尾，进而在块级产出「Q1 含下一题分值/题干措辞」的串题。
_ESSAY_ANS_START_RE = re.compile(
    r'^[ \t　]*(?:[（(]?\s*(?:\d{1,2}|[一二三四五六七八九十]{1,3})\s*[）)]?\s*[、.．]?\s*)?'
    r'[【\[]?\s*(?:参考答案|答案)\s*[】\]]?\s*[：:]?'
    # 允许段起点行**带正文**：实测 2019 国考省级卷 line 303 的
    # `2、【参考答案】发展经济挖掘文化美化环境弘扬正气建设好新农村`
    # 段标记与答案正文同行，若要求行尾必须为空（`\s*$`）就会漏识别段起点，
    # 导致第 2 题答案并进第 1 段尾 → Q1/Q2 answer 含下一题分值与题干措辞 → 串题。
    r'\S'
)
# 带分值的纯段头：2022 行政执法卷 `一、（15 分）`
_ESSAY_ANS_SEG_BRACKET_RE = re.compile(
    r'^[ \t　]*[一二三四五六七八九十]{1,3}\s*[、.．]?\s*[（(]\s*\d{1,3}\s*分\s*[）)]'
)


def _essay_is_ans_anchor(ls: str) -> bool:
    """该行是否是答案区**段起点**（用于切分答案段）。

    覆盖全语料实测到的全部形态：
      · `参考答案` / `参考答案：` / `【参考答案】`（独立行）
      · `1、参考答案：` / `一、参考答案（F）`（编号）
      · `一、（15 分）`（纯分值段头）

    排除项（易错点）：
      · 解析标记（`参考答案说明` 等）是段内分界，不是段起点
      · 行中有实际正文内容的（如 `参考答案从"…`开头）不是段起点
    """
    if _essay_is_analysis_mark(ls):
        return False
    # ★ 无编号的 `【参考答案】` **不是**段起点。
    #   实测 2019 国考省级卷是「审题及答题思路 + 参考答案」双段式版式，
    #   答案区 5 题共出现 7 处"参考答案"字样：
    #     197 `1、参考答案：`      ← 段起点（题号1）
    #     303 `2、【参考答案】`    ← 段起点（题号2）
    #     319 `3、参考答案：`      ← 段起点（题号3）
    #     328 `【参考答案】`      ← **同题内**的答案主体，不是新题
    #     346 `4、参考答案：`      ← 段起点（题号4）
    #     353 `【参考答案】`      ← 同题内的答案主体
    #     361 `5、参考答案：`      ← 段起点（题号5）
    #   若把裸 `【参考答案】` 当段起点，7 段去配 5 题，按序配对整体错位
    #   → 后续题答案被贴到前面题上 → 串题。
    #   段起点必须带**题号或分值**；裸括号形式只作同段内标记。
    if re.match(r'^[ \t　]*[（(]?\s*(?:\d{1,2}|[一二三四五六七八九十]{1,3})\s*[）)]?\s*[、.．]?\s*'
                r'[【\[]?\s*(?:参考答案|答案)\s*[】\]]?\s*[（(]\s*[A-Za-z]\s*[）)]', ls):
        # ★ 带卷别后缀的「一、参考答案（H）」「参考答案（F）」**不是**段起点。
        #   实测 2021 国考副省级/地市级是「H/F 两套答案」版式：
        #     240 一、参考答案（H）  250 参考答案（F）
        #     259 二、参考答案（H）  267 参考答案（F）
        #     275 三、参考答案（H）  287 参考答案（F） ……
        #   5 道题共 10 处答案锚点。若每处都切段，10 段去配 5 题 → 段数不等 →
        #   5 题全部误报 `answer_block_count_mismatch`（阻断 30→35 的退步来源）。
        #   H/F 是同一题的两套参考答案，不是新题。
        #   判据：段起点必须带**中文/阿拉伯题号**，且不得带 (H)/(F) 这类卷别后缀。
        return False
    if re.match(r'^[ \t　]*[【\[]\s*(?:参考答案|答案)\s*'
                r'(?:[一二三四五六七八九十]{1,3}|\d{1,2})?\s*[】\]]', ls):
        # ★ 括号形式**带序号**时同样不是段起点（序号可选，故并入本条）。
        #   实测 2018 地市级卷第 1 题给了两套参考答案：
        #     194 1、参考答案：      ← 段起点（题号1）
        #     195 【参考答案一】    ← 同题内第 1 套，不是新题
        #     201 【参考答案二】    ← 同题内第 2 套，不是新题
        #     207 2、参考答案：    ← 段起点（题号2）
        #   若把两个变体都当段起点，7 段去配 5 题 → answer_block_count_mismatch
        #   → 整卷 5 题被阻断。序号表示「同一题的第几套答案」，不是题号。
        return False
    if _ESSAY_ANS_START_RE.match(ls) or _ESSAY_ANS_SEG_BRACKET_RE.match(ls):
        return True
    return bool(_ESSAY_ANS_ALONE_RE.match(ls) or _ESSAY_ANS_INLINE_RE.search(ls)
                or _ESSAY_ANS_NUMBERED_RE.match(ls) or _ESSAY_ANS_SEG_RE.match(ls))


def _essay_looks_like_question_number(line: str, style: str) -> bool:
    """该行是否是真题号行（用于答案段的段尾兜底）。

    复用 `_essay_split_questions` 的同一套判据：体例正则 + 「题号+分值同行」严格判据。
    ⚠️ 必须要求分值：答案正文里大量 `1.经济价值。 2.生态能力。` 这类分点，
    若只靠题号正则会把它们当成新题号，导致答案被切碎。
    """
    s = (line or '').strip()
    if not s or _essay_is_analysis_mark(s) or _essay_is_ans_anchor(s):
        return False
    # ★ 裸「问题X」独占一行时，无需分值即可判定为新题号边界。
    #   实测 2023 副省/地市卷答案区（line 244/258/269/288…）：
    #     参考答案
    #     问题一        ← 裸标记，答案本身不含分值
    #     1.巧在景观优美。…
    #     问题二        ← 若仍要求分值 → 段尾兜底失效
    #   → trailing_segments 只切出 1 段 ≠ 5 段 → 整卷 5 题全被阻断。
    #   `_ESSAY_BARE_WORD_RE` 以 `$` 锚定整行，故它只会匹配「独占一行的裸标记」。
    #   安全边界：答案正文分点形如 `1.经济价值。` `一、全流域…`，绝不会是裸「问题X」，
    #   故此例外不会把答案分点误判为新题号，分值要求对该场景仍然生效。
    if _ESSAY_BARE_WORD_RE.match(s):
        return True
    m = _ESSAY_NUM_RES.get(style, _ESSAY_HALF_NUM_RE).match(s)
    if not m:
        return False
    return bool(_ESSAY_SCORE_RE.search(s))


def _essay_split_answer_analysis(seg_lines: List[str]) -> Tuple[List[str], List[str]]:
    """把一个答案段切成 (答案行, 解析行)。

    全语料实测的规则（优先级从高到低）：
      1. `参考答案说明` / `【参考答案说明】` / `思路方面` 等**解析标记**出现即切换到解析，
         该行**归入解析**（用户原话：答案为参考答案，答案解析为参考答案说明）。
      2. 解析标记之前的内容全部归入答案。
      3. 段内无解析标记时，解析留空 —— 绝不把答案当解析（6% 的文档本就无分界）。

    返回 ([答案行], [解析行])，两者都不含解析标记行本身。
    """
    ans_lines: List[str] = []
    ana_lines: List[str] = []
    seen_mark = False
    for l in seg_lines:
        if _essay_is_analysis_mark(l):
            if not seen_mark:
                seen_mark = True
            # 解析标记行的正文（如"本参考答案从…五个方面"）归入解析
            body = _ESSAY_ANALYSIS_MARK_RE.sub('', l).strip()
            if body:
                ana_lines.append(body)
            continue
        (ana_lines if seen_mark else ans_lines).append(l)
    # ===== 去重校验：答案与解析不得包含对方=====
    # 用户原话：「不能区分答案和答案解析，导致答案解析为空」
    # 以及实测截图里 `参考答案说明` 同时出现在 answer 与 analysis 两处。
    # 根因是按解析标记切分时，若标记行之后又出现答案正文（或标记本身被
    # 两侧同时收下），同一段文字会落进两个字段。
    # 规则：以**先切出的部分**为准，另一侧若是其子串则置空，绝不两边都留。
    if ans_lines and ana_lines:
        _a_norm = re.sub(r'\s+', '', '\n'.join(ans_lines))
        _n_norm = re.sub(r'\s+', '', '\n'.join(ana_lines))
        # 解析是答案的子串 → 说明文字被重复收下，以答案为准
        if _n_norm and _n_norm in _a_norm:
            ana_lines = []
        # 答案是解析的子串 → 答案被误并入解析，以解析为准
        elif _a_norm and _a_norm in _n_norm:
            ans_lines = []
    return ans_lines, ana_lines
_ESSAY_ANS_NUMBERED_RE = re.compile(r'^[一二三四五六七八九十]+\s*、\s*参考答案\s*[（(]?\s*([HFhf])?\s*[）)]?', re.M)
_ESSAY_ANSNOTE_RE = re.compile(r'参考答案说明\s*[:：]?')
_ESSAY_MATERIAL_ANCHOR_RE = re.compile(
    # P3-6：「材料」二字可能重复、且材料块编号会粘在标题行尾
    # （实测 2022 国考副省级卷 line 11：`二、给定材料材料1`）。
    r'^[ \t　]*(?:[一二三四五六七八九十]+\s*、\s*)?给定(?:材料|资料)+(?:[ \t　]*\d{1,2})?[ \t　]*$')
_ESSAY_NOISE_RE = re.compile(r'^[ \t　]*(?:[一二三四五六七八九十]+\s*、\s*)?注意事项[ \t　]*$')
_ESSAY_MATERIAL_BLOCK_RE = re.compile(r'^[ \t　]*材料\s*(\d+)[ \t　]*$')
# 半角题号：安徽/多省联考体
_ESSAY_HALF_NUM_RE = re.compile(r'^[ \t　]*(\d{1,2})\s*[.．、](?![\d])[ \t　]*\S')
# 全角阿拉伯题号：国考体
_ESSAY_FULL_NUM_RE = re.compile(
    r'^[ \t　]*[（(]\s*(\d{1,2}|[一二三四五六七八九十]{1,3})\s*[）)][ \t　]*\S'
)
# 全角中文数字题号：2018 地市级等卷的「（一）（二）」体例
# 中文数字题号。同时支持两种形态：
#   ① 带圆括号：2018 地市级卷 `（一）…`
#   ② 裸数字 + 顿号：2022 国考副省级卷 `一、根据"给定资料 1"，…（10 分）`
#      该卷题目区用 `一、`~`五、`，答案区同样用 `一、(10 分)`，
#      两区靠分值窗口 + monotonic（题目区先命中且必须连续）区分。
#      ⚠️ 答案正文里也有 `一、全流域"一盘棋"。…` 这类分点，由分值窗口排除。
# 捕获组统一包住两种形态，保证 `m.group(1)` 在所有调用点一致可用；
# `_essay_cn_to_int` 负责剥离括号/顿号。
_ESSAY_CN_NUM_RE = re.compile(
    r'^[ \t　]*((?:[（(]\s*[一二三四五六七八九十]+\s*[）)]'
    r'|[一二三四五六七八九十]+\s*[、．.、]))[ \t　]*\S'
)
# 「问题一：」体例：2022 国考行政执法卷等
# 「问题一」体例。实测存在两种写法，故两种都要认：
#   ① 带冒号同行正文：2022 国考行政执法卷 `问题一："给定资料1"反映了…`
#   ② 裸标记独占一行：2023 国考副省卷   `问题一`  ← 换行，无冒号、无正文
# ② 的判据严格性：正文行不可能以「问题 + 中文数字」开头且行尾为空。
#   实测该卷全文仅 10 处匹配，且 rest 全为空，恰好是题目区 5 个 + 答案区 5 个，
#   正文零误命中 —— 故允许「冒号+正文」或「行尾为空」二者之一即可。
_ESSAY_WORD_NUM_RE = re.compile(
    r'^[ \t　]*问\s*题\s*([一二三四五六七八九十]+)\s*'
    r'(?:[：:][ \t　]*\S|[ \t　]*$)'
)
# 裸标记形态：`问题一` 独占一行、行尾无正文。
# 与「同行带正文」的 `问题一："给定资料1"…` 区分开 —— 二者的分值距离不同。
_ESSAY_BARE_WORD_RE = re.compile(
    r'^[ \t　]*问\s*题\s*[一二三四五六七八九十]+\s*[：:]?\s*$'
)


def _essay_score_scope(lines: List[str], i: int, s: str, strict: bool) -> str:
    """取该候选题号行的「分值判定作用域」。

    ★ 窗口宽度必须按标记形态区分，否则两头出错：

    形态 A —— 题号与题干同行（`1. 请根据…`、`问题一："给定资料1"…`）：
        分值在本行或紧邻下一行，2 行窗口足够。
        ⚠️ 不可放宽到 5 行：实测 2025 辽宁B卷答案里，答案正文分点
        `5.强化新农人服务。…` 后 5 行内能看到下一题的 `（20分）`
        → 分点被误收 → monotonic 被污染 → 真题被丢弃（少切 17%）。

    形态 B —— 裸标记独占一行（`问题一` 后换行写题干，实测 2023 国考副省卷）：
        分值在下方第 2~3 行，2 行窗口会漏。实测该卷五题分值距离为
        2/2/2/3/3 行，故取 4 行。
        该形态放宽是安全的：其题号标记 `问题X` 不会与答案正文分点混淆
        （答案分点是 `1.` `2.`，命中的是 half 正则而非 word 正则）。
    """
    if strict:
        return lines[i]
    if _ESSAY_BARE_WORD_RE.match(s) or _ESSAY_ORDINAL_Q_RE.match(s):
        return '\n'.join(lines[i:i + 4])
    return '\n'.join(lines[i:i + 2])


def _essay_score_scope_to_boundary(lines: List[str], i: int, style: str) -> str:
    """取候选题号行直到「下一个同形态标记行 / 答案锚点」为止的作用域。

    ★ 为什么必须有它：固定行数窗口在申论上两头堵死。
      - 窗口太紧（2 行）→ 长题干题的分值落在题号行下第 3 行，题号被判废：
        实测 2020 省级卷 line 215 `（4）…`，分值 `（25分）` 在 line 217；
        2019 省级卷 `（5）` 分值在 188；2022 地市级卷 `5.` 分值在 256。
        三卷分别漏检 2/1/1 题 → trailing_segments 与题数不等 → 整卷被阻断。
      - 窗口太松（历史 5 行）→ 要求子项与题号同为 `（N）` 形态，会"看到"
        下一题的分值而被误判为题号，这正是先前丢失 17% 的机制。

    本函数以「下一个同形态标记」为边界而非固定行数，与窗口宽度解耦：
      真题     `（4）调研结束后…`    分值在下 3 行，下一 `（1）` 在更后面 → 收到分值
      要求子项 `（1）问题梳理全面、准确；` 下一 `（2）` 紧邻其后        → 收不到分值

    ⚠️ 仅用于**放宽**判定（与既有窗口取或），绝不用于收紧，避免回退已有成果。
    """
    own = _ESSAY_NUM_RES.get(style)
    for j in range(i + 1, len(lines)):
        t = (lines[j] or '').strip()
        if not t:
            continue
        if _ESSAY_FULL_NUM_RE.match(t) or _essay_is_ans_anchor(t):
            return '\n'.join(lines[i:j])
        if own is not None and style != 'full' and own.match(t):
            return '\n'.join(lines[i:j])
    return '\n'.join(lines[i:])


_CN_DIGITS = {'一': 1, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}
# 要求特征词（用于全角体下把"要求子项"从"题号"里排除）
_ESSAY_REQ_WORDS = (
    '准确全面', '准确、全面', '恰当提炼', '不超过', '紧扣资料', '条理清晰',
    '内容具体', '语言流畅', '逻辑清晰', '观点明确', '自选角度', '字数',
    '全面、准确', '分析全面', '对策得当', '针对性强', '言之有理', '不超过',
)
_ESSAY_VALID_TYPES = ('简答题', '论述题', '写作题', '简述题', '议论文/写作')


def _essay_norm_fp(s: str) -> str:
    """题干指纹：去所有空白与标点，仅留文字与数字，用于跨文档比对同一题。"""
    return re.sub(r'[\s　·．.、,，;；:：!！?？\'"“”‘’()（）《》<>\[\]【】—\-]', '', s or '')


def _essay_find_score(seg: str):
    """取一段文本里的分值；同一题内分值可能重复出现（题干 + 要求各一次），
    取首个即可 —— 不做求和，避免 2022 行政执法卷那类"10 个锚点/5 题"的误算。"""
    m = _ESSAY_SCORE_RE.search(seg or '')
    return int(m.group(1)) if m else None


def _essay_cn_to_int(s: str) -> int:
    """中文数字转阿拉伯（仅需 1..10，申论题号不会更大）。

    ⚠️ 入参可能是**带包装**的形态，不能直接按长度判断：
        `（一）`（带圆括号，2018 地市级卷）
        `一、`（裸数字 + 顿号，2022 国考副省级卷）
    故先剥离括号/顿号等非中文数字字符，再做长度分派。
    """
    # 只保留中文数字字符，剥离 `（）`、`、`、`．`、`.` 等包装
    s = ''.join(ch for ch in (s or '') if ch in _CN_DIGITS or ch == '十')
    if not s:
        return 0
    if s == '十':
        return 10
    if len(s) == 1:
        return _CN_DIGITS.get(s, 0)
    if len(s) == 2 and s[0] == '十':
        return 10 + _CN_DIGITS.get(s[1], 0)
    if len(s) == 2 and s[1] == '十':
        return _CN_DIGITS.get(s[0], 0) * 10
    if len(s) == 3 and s[1] == '十':
        return _CN_DIGITS.get(s[0], 0) * 10 + _CN_DIGITS.get(s[2], 0)
    return 0


def _essay_num_to_int(raw: str) -> int:
    """题号文本统一转阿拉伯数字，**兼容 `5` 与 `五` 两种写法**。

    申论真题会在同一份卷子里混用记法：实测 2019 国考地市级卷
    Q1~Q4 用 `（1）（2）（3）（4）`，Q5 却用 `（五）`。
    括号体例本质相同，必须都能认 —— 否则体例票数 4:1 压过 `（五）`，
    该题被整批丢弃（4 题 ≠ 5 段答案 → 整卷answer_block_count_mismatch）。
    """
    s = (raw or '').strip()
    if s.isdigit():
        return int(s)
    return _essay_cn_to_int(s)


def _essay_norm_kangxi(s: str) -> str:
    """把 PDF 提取出的**康熙部首**还原为标准汉字。

    实测 2023 国考行政执法卷题号行是 `第⼀题`，其中 ⼀ 是 U+2F00
    KANGXI RADICAL ONE，而不是 U+4E00 CJK 汉字「一」——
    正则里的 `[一二三四五六七八九十]` 完全匹配不到，整卷掉进选择题分支。
    仅对 U+2F00~U+2FDF 区段做 NFKC 还原，不对全文做 NFKC
    （全文归一化会把全角括号等一并改写，影响面不可控）。
    """
    if not s or not any('\u2f00' <= ch <= '\u2fdf' for ch in s):
        return s
    return ''.join(unicodedata.normalize('NFKC', ch) if '\u2f00' <= ch <= '\u2fdf' else ch
                   for ch in s)


# 第 7 种题号形态：`第一题` / `第1题`（2023 国考行政执法卷），标记独占一行，
# 题干在下方 1~3 行、分值再往后 —— 与裸「问题X」同属「标记独占行」形态。
_ESSAY_ORDINAL_Q_RE = re.compile(
    r'^[ \t　]*第\s*(\d{1,2}|[一二三四五六七八九十]{1,3})\s*题(?![ \t　]*[：:]?[ \t　]*\S)'
    r'[ \t　]*$'
)


_ESSAY_NUM_RES = {
    'ordinal': _ESSAY_ORDINAL_Q_RE,
    'half': _ESSAY_HALF_NUM_RE,
    'full': _ESSAY_FULL_NUM_RE,
    'cn': _ESSAY_CN_NUM_RE,
    'word': _ESSAY_WORD_NUM_RE,
}


def _essay_questions_floor(lines: List[str]) -> int:
    """返回「作答要求区」起始行号；题号候选必须落在该行之后。

    合订本开头是「一、注意事项」，其中的 "1. 2. 3." 会被半角正则命中。
    实测（2022 国考地市级卷）：注意事项占 line 3-11，真题在 line 239 之后，
    不设下界就会把 6 条注意事项当成前 6 题。用作答要求锚点/材料锚点做下界即可隔离。
    """
    for i, ln in enumerate(lines):
        s = ln.strip()
        if re.match(r'^[一二三四五六七八九十]+\s*、\s*作答要求', s):
            return i
        if s.startswith('作答要求'):
            return i
    # 无「作答要求」标题时，退回用材料锚点（材料区之后的才是题目）
    for i, ln in enumerate(lines):
        if _ESSAY_MATERIAL_ANCHOR_RE.match(ln.strip()):
            # 从材料区往后找第一道题（材料块标题行不算），这里直接返回锚点行，
            # 由分值窗口进一步过滤
            return i
    return 0


def _detect_essay_numbering(lines: List[str]) -> Optional[str]:
    """判定题号样式：'half'（1.）/ 'full'（（1））/ 'cn'（（一））/ None。

    判据分两级，**严格级优先**：
      严格级：题号与分值标记在**同一行**。这是最精确的信号 ——
        安徽卷 "1. 根据“给定资料1”，请谈谈E县…（15分）"
        国考卷 "（1）根据“给定资料1”，对调研组的调研材料…（15 分）"
        而要求子项 "（1）准确全面；" 与答案分点 "1. 创新项目落地机制。"
        所在行都不含分值，故不会被误判。
      宽松级：题号行下方 5 行窗口内出现分值。仅当严格级一个都没命中时才启用，
        用于兜住那些分值被 PDF 换行拆到下一行的卷。

    ⚠️ 宽松级单独使用会造成严重误判（实测 2023 安徽B卷）：
      要求子项 "（1）准确全面；"（line 149）下方 5 行内含下一题的 "（25分）"（line 152），
      会被当成题号 → 3 道真题只切出 3 个"要求子项"块，真题全丢。
    """
    floor = _essay_questions_floor(lines)
    res = _ESSAY_NUM_RES

    def _scan(strict: bool) -> Dict[str, int]:
        tally = {style: 0 for style in res}
        for idx in range(floor, len(lines)):
            s = lines[idx].strip()
            if not s:
                continue
            # ★ 章节标题不算题号证据（与 _essay_split_questions 保持一致）。
            #   实测 2022 国考副省级卷 line 198 `三、作答要求` 会被 cn 正则
            #   命中，若计票则抬高 cn 票数并污染首个候选。
            if _ESSAY_SECTION_HEAD_RE.match(s):
                continue
            if strict:
                scope = lines[idx]          # 仅本行
            else:
                # ★ 窗口按标记形态区分，详见 _essay_score_scope 的 docstring。
                #   裸「问题X」独占一行 → 4 行窗口（分值在下方 2~3 行）
                #   题号与题干同行     → 2 行窗口（放宽会重演少切 17% 的回归）
                scope = _essay_score_scope(lines, idx, s, False)
            for style, rx in res.items():
                m = rx.match(s)
                if not m:
                    continue
                if style == 'cn' and not _essay_cn_to_int(m.group(1)):
                    break
                # ★ 与 _essay_split_questions 同一道题干实质内容守卫，
                #   两处口径必须一致，否则体例判定与切题会分裂。
                if style == 'cn' and _essay_cn_body_len(s) < 8:
                    break
                # ★ 分值判定：既有窗口 **或** 「下一个同形态标记为边界」作用域，
                #   二者取或 —— 纯放宽，不收紧。边界作用域依赖 style，故必须在
                #   体例循环内判定。strict 模式保持「仅本行」，不受放宽影响。
                if _ESSAY_SCORE_RE.search(scope):
                    tally[style] += 1
                    break
                if not strict and _ESSAY_SCORE_RE.search(
                        _essay_score_scope_to_boundary(lines, idx, style)):
                    tally[style] += 1
                    break
        return tally

    tally = _scan(True)
    if max(tally.values()) > 0:
        return max(tally.items(), key=lambda kv: kv[1])[0]
    tally = _scan(False)
    return max(tally.items(), key=lambda kv: kv[1])[0] if max(tally.values()) > 0 else None


_ESSAY_SECTION_HEAD_RE = re.compile(
    r'^[ \t　]*[（(]?\s*(?:\d{1,2}|[一二三四五六七八九十]{1,3})\s*[）)]?\s*[、.．]?\s*'
    r'(?:作答要求|答题要求|参考答案|给定材料|给定资料|材料)'
    # 章节标题必须在关键词后立即收尾（可带材料序号/冒号），
    # 不能把「2. 给定材料2中提到……」这类真题行误当标题。
    r'\s*(?:\d{1,2}|[一二三四五六七八九十]{1,3})?\s*(?:[：:]\s*)?$'
)

# 作答要求区起点：该区内的题目可能因分页/截断丢失分值标记，
# 但仍是真题（P3-6 锚点修复）。
_ESSAY_REQUIREMENTS_HEAD_RE = re.compile(
    r'^[ \t　]*[一二三四五六七八九十]{1,3}\s*[、.．]\s*(?:作答要求|答题要求)[ \t　]*$'
)


def _essay_cn_body_len(s: str) -> int:
    """题号行剥掉「题号 + 分值 + 标点」后的**实质题干长度**。

    用于把真题目行与答案区标记区分开：
      真题目   `一、根据"给定资料 1"，请你谈谈…（10 分）` → 剩 20+ 字
      答案标记 `一、(15 分)`                          → 剩 0 字
    只数实义字符，标点与空白一律不计。
    """
    body = _ESSAY_CN_NUM_RE.sub('', s or '', count=1)
    body = _ESSAY_SCORE_RE.sub('', body)
    return len(re.sub(r'[\s、.．:：,，。;；()（）「」“”"\'《》]', '', body))


def _essay_split_questions(lines: List[str], style: str):
    """按判定出的题号样式切出 (题号, 行号, 卷别标记) 列表。

    ★ 分值窗口从 5 行收紧为 2 行（题号行 + 紧邻下一行）——这是 P0 修复。
    真实故障（实测 2025 辽宁B卷答案，生产路径 pdfplumber）：
        答案正文里的编号分点被 pdfplumber 去掉行首缩进后变成行首数字：
            '1.培训选择多样。结合实际，细分培训类别…'
            '2.全产业链培训。定位优势产业…'   …共 5 条
        它们被半角题号正则命中，而 5 行窗口能「看到」下一题的`（20分）`
        → 分点被误收 → monotonic 的 last 被抬到 5
        → 后面真正的第 2/3/4 题因「非递增」被全部丢弃。
        对照：同一文件裸 pymupdf 切 [1,2,3,4]（缩进保留，分点不以数字开头），
              pdfplumber 切 [1,2,5]。

    为什么 2 行够用（已逐份核对真实行文）：
        · 同行型：`1. 请根据"给定资料1"，…（15分）`      → 本行命中
        · 隔行型：`3. 市有关部门来M县…拟写一份基层治理情况汇报提`
                  `纲。（25分）`                → 下一行命中
        · 分点型：`5.强化新农人服务。出台实用人才职称评审办法…`
                  其后 2 行内**无分值**                → 被正确排除
    ⚠️ 不要再放宽回5 行。历史上正是「宽松窗口」导致要求子项
       `（1）准确全面；`被误判为题号（安徽B卷 4 块→3 块真���全丢）。

    monotonic 抗污染加固：
        ① 首个候选必须为 1（申论题号必然从 1 开始；分点若被误收，
           首个候选会是某个 >1 的分点号，据此可整体判废）
        ② 剪枝后再校验「题号集合必须连续」，不连续说明判据被污染，
           宁可少切也不产出错位数据（交由 blocked 机制阻断）
    """
    num_re = _ESSAY_NUM_RES.get(style, _ESSAY_HALF_NUM_RE)
    floor = _essay_questions_floor(lines)
    req_start = None
    for _i, _ln in enumerate(lines):
        if _ESSAY_REQUIREMENTS_HEAD_RE.match(_ln.strip()):
            req_start = _i
            break
    raw = []
    for i in range(floor, len(lines)):
        m = num_re.match(lines[i])
        if not m:
            continue
        # ★ 章节标题不是题号。实测 2022 国考副省级卷：
        #     198 | '三、作答要求'   ← 被 cn 正则当成 num=3 的候选
        #     199 | '一、根据"给定资料 1"，…（10 分）'  ← 真题 1
        #   若不排除，首个候选是 3 而非 1 → monotonic 守卫整批判废 → 卷子解析失败。
        if _ESSAY_SECTION_HEAD_RE.match(lines[i].strip()):
            continue
        # ★ 题干实质内容守卫：题号行不能「只有分值、没有题干」。
        #   实测 2022 行政执法卷答案区 line 259+ 是 `一、(15 分)` —— 裸数字+分值、
        #   零题干。若把它当题号，题目区会被答案区顶替，产出 content 为空、
        #   score=1 的**废块**，比被阻断更糟（虚增解析成功数）。
        #   真实题目行去掉题号与分值后仍有大量题干
        #   （`一、根据"给定资料 1"，请你谈谈…（10 分）` → 剩 20+ 字）。
        if style == 'cn' and _essay_cn_body_len(lines[i].strip()) < 8:
            continue
        qno = _essay_num_to_int(m.group(1))
        if qno <= 0:
            continue
        # ★ 窗口按标记形态区分（与 _detect_essay_numbering 共用同一 helper，
        #   两处口径必须一致，否则体例判定与切题会分裂）。
        window = _essay_score_scope(lines, i, lines[i].strip(), False)
        # ★ 分值判定：既有窗口 **或** 「下一个同形态标记为边界」作用域，二者取或
        #   —— 纯放宽，不收紧。边界作用域让长题干题（分值落在题号行下第 3 行）
        #   不再漏检，同时要求子项因紧邻下一 `（N）` 而收不到分值、被正确排除。
        #   与 _detect_essay_numbering._scan 同一口径，两处必须一致。
        has_score = (
            _ESSAY_SCORE_RE.search(window)
            or _ESSAY_SCORE_RE.search(_essay_score_scope_to_boundary(lines, i, style))
        )
        if not has_score:
            # 作答要求区内被分页/截断吞掉分值的题：仅当它严格接续已确认题号
            # （raw[-1] + 1）时放行，避免把答案区分点当题目（P3-6）。
            if not (req_start is not None and i > req_start and raw
                    and qno == raw[-1][0] + 1):
                continue
        variant = ''
        mv = re.search(r'[（(]\s*([HFhf])\s*[）)]', lines[i])
        if mv:
            variant = mv.group(1).upper()
        raw.append((qno, i, variant))

    # ① 首个候选必须为 1：申论题号从 1 起。若首个候选 >1，
    #    说明命中的第一个是答案分点而非真题号，整批判废。
    if not raw or raw[0][0] != 1:
        return []

    pruned: List[Tuple[int, int, str]] = []
    last = 0
    for qno, idx, variant in raw:
        if qno > last:
            pruned.append((qno, idx, variant))
            last = qno

    # ② 连续性校验：题号必须构成 1..N。出现跳号说明分值窗口仍被污染，
    #    此时宁可少切也不要错位数据 —— 调用方会因段数不等而 blocked。
    if pruned:
        nums = [q for q, _, _ in pruned]
        if nums != list(range(1, len(nums) + 1)):
            #跳号：退回「只保留题号 <= 已确认最大连续值」的部分
            contiguous: List[Tuple[int, int, str]] = []
            expect = 1
            for item in pruned:
                if item[0] == expect:
                    contiguous.append(item)
                    expect += 1
            pruned = contiguous
    return pruned


def _essay_collect_materials(lines: List[str], q_start: int):
    """抽取材料正文（给定材料锚点 ~ 第一个题号行）与材料小标题列表。"""
    anchor = None
    for i in range(min(q_start, len(lines))):
        if _ESSAY_MATERIAL_ANCHOR_RE.match(lines[i].strip()):
            anchor = i
            break
    if anchor is None:
        return None, []
    blocks = []
    for i in range(anchor, q_start):
        m = _ESSAY_MATERIAL_BLOCK_RE.match(lines[i].strip())
        if m:
            blocks.append((int(m.group(1)), i))
    body = '\n'.join(lines[anchor:q_start]).strip()
    # 去掉锚点行本身
    body = re.sub(r'^[ \t　]*(?:[一二三四五六七八九十]+\s*、\s*)?给定(?:材料|资料)[ \t　]*\n', '', body)
    titles = ['材料%d' % n for n, _ in blocks]
    return (body or None), titles


_ESSAY_REQ_MARK_RE = re.compile(r'(?<![\u4e00-\u9fa5])(?:作答要求|要求)\s*[:：]?')
# 要求子项：全角/半角括号编号，或 1. / 1、 形式。用零宽切分，保留编号本身。
_ESSAY_REQ_ITEM_SPLIT_RE = re.compile(r'(?=(?:[（(]\s*\d{1,2}\s*[）)]|\d{1,2}[.、．]))')
# 兜底：题干末尾「（15分）」后紧跟「（1）」，说明原文省略了“要求”二字。
_ESSAY_REQ_SCORE_THEN_ITEM_RE = re.compile(
    r'[（(]\s*\d{1,3}\s*分\s*[）)]\s*(?=[（(]\s*1\s*[）)])'
)


def _split_essay_requirements(text: str) -> tuple[str, List[str]]:
    """把申论题的「题干」与「要求」拆开，避免要求被当成题干正文。

    返回 (stem, requirements)。requirements 保留原始编号（（1）/1.），
    因为前端和导出需要按考生看到的顺序展示；没有编号时整段作为一条。
    """
    raw = text or ''
    mark = _ESSAY_REQ_MARK_RE.search(raw)
    if mark:
        stem = raw[:mark.start()].strip()
        after = raw[mark.end():].strip()
    else:
        # 无“要求”字样时，只在“分值 + （1）”这一强特征下兜底，
        # 不能把普通题干里的“要求你……”误判成要求区。
        score = _ESSAY_REQ_SCORE_THEN_ITEM_RE.search(raw)
        if not score:
            return raw.strip(), []
        stem = raw[:score.end()].strip()
        after = raw[score.end():].strip()

    if not after:
        return stem, []
    parts = [p.strip() for p in _ESSAY_REQ_ITEM_SPLIT_RE.split(after) if p.strip()]
    # 若切分产生多个片段，但第一段不是编号（例如正文里偶然出现“1.”），
    # 则退回整段，避免把要求正文切碎。
    if len(parts) > 1 and not re.match(r'^(?:[（(]\s*\d{1,2}\s*[）)]|\d{1,2}[.、．])', parts[0]):
        parts = [after]
    return stem, parts or [after]


def _essay_is_requirement_run(block_lines: List[str], start: int, style: str) -> bool:
    """判断 start 行起是否为"要求子项序列"。硬判据：整段无分值标记。"""
    seg = '\n'.join(block_lines[start:])
    return not _ESSAY_SCORE_RE.search(seg)


# PDF 分页残留：整行只有一个「页码」标记，会把跨行的分值劈成两半。
#   实测 2018 地市级卷 line 168~170：
#     …分析他为什么感到压力很大。（10
#     - 4 -                              ← 分页页码残留
#     分）                ← 分值断成两半，`[（(]\s*\d+\s*分\s*[）)]` 永不匹配
# 数字形式要求**两侧都有**短横线，避免把合法的正文行（如答案分点「4」）误抹。
_ESSAY_PAGE_MARK_RE = re.compile(
    r'^[ \t　]*(?:'
    r'[-—–―=＝]{1,3}[ \t　]*\d{1,4}[ \t　]*[-—–―=＝]{1,3}'
    r'|第[ \t　]*\d{1,4}[ \t　]*页(?:码)?'
    r')[ \t　]*$'
)


def _essay_strip_page_marks(lines: List[str]) -> List[str]:
    """把纯页码残留行置空（不删行，保持行号稳定，作用域拼接仍可跨行匹配）。"""
    if not any(_ESSAY_PAGE_MARK_RE.match((l or '').strip()) for l in lines):
        return lines
    return ['' if _ESSAY_PAGE_MARK_RE.match((l or '').strip()) else l for l in lines]


def _parse_essay_document(text: str) -> Optional[List[Dict[str, Any]]]:
    """申论文档 → 题目块列表；非申论体例返回 None。

    返回的块在原有键之外新增：
      requirements    要求清单（list[str]）
      material_text   共享材料全文（仅第一块携带，避免重复占用内存）
      material_titles 材料小标题列表（仅第一块）
      low_confidence  题干指纹是否未能对齐
      blocked         是否存在阻断性问题（映射不可信）
      block_reasons   阻断原因列表
    """
    # ★ 先把康熙部首还原为标准汉字（`第⼀题` → `第一题`），再抹掉纯页码残留行
    #   （置空不删行，保住行号），否则跨行分值会被分页符劈开。
    lines = _essay_strip_page_marks([_essay_norm_kangxi(l) for l in text.split('\n')])
    style = _detect_essay_numbering(lines)
    if style is None:
        return None

    # 锚点门槛：至少命中 2 个申论特征才认定为申论（材料锚点 / 题号 / 答案锚点）
    hits = 0
    if any(_ESSAY_MATERIAL_ANCHOR_RE.match(l.strip()) for l in lines):
        hits += 1
    if _essay_split_questions(lines, style):
        hits += 1
    if (_ESSAY_ANS_ALONE_RE.search(text) or _ESSAY_ANS_INLINE_RE.search(text)
            or _ESSAY_ANS_NUMBERED_RE.search(text)):
        hits += 1
    if hits < 2:
        return None

    numbers = _essay_split_questions(lines, style)
    if not numbers:
        return None

    material_text, material_titles = _essay_collect_materials(lines, numbers[0][1])

    # ---- 形态①判定：全部答案锚点都落在「最后一个题号之后」→ 文末统一答案区 ----
    # 合订本（2018/2019/2020/2022 国考真题卷及答案）把 5 份参考答案集中放在
    # 文末，此时「就地配对」找不到每题的答案，必须改为按序切分答案区再顺序配对。
    # 形态②③（分离型答案 PDF）答案紧随各题，就地配对即可。
    last_q_line = numbers[-1][1]

    def _first_anchor_pos(from_line: int) -> Optional[int]:
        for i in range(from_line, len(lines)):
            if _essay_is_ans_anchor(lines[i].strip()):
                return i
        return None

    tail_anchor = _first_anchor_pos(last_q_line)
    # 最后一个题号之前完全没有答案锚点 → 认定为形态①
    head_anchor = _first_anchor_pos(0)
    head_has_answer = head_anchor is not None and head_anchor < last_q_line
    trailing_block = (tail_anchor is not None) and not head_has_answer

    # 形态①：把文末答案区按答案锚点切成 N 段，与题目按序一一对应
    trailing_segments: List[List[str]] = []
    if trailing_block:
        tail_lines = lines[tail_anchor:]
        cur: List[str] = []
        started = False
        for l in tail_lines:
            is_anchor = _essay_is_ans_anchor(l.strip())
            # ★ 段尾兜底：答案段内若出现**下一个题号行**，立即截断。
            #   这是串题的最终保险 —— 无论段起点正则是否漏识别形态，
            #   都不允许一个答案段跨越到下一题。
            #   实测 2019 国考省级卷 line 303 是 `2、【参考答案】`：
            #   段起点漏识别 → 第2题答案并进第1段尾 → Q1/Q2/Q3 的 answer 里
            #   出现下一题的分值与题干措辞 → 串题。
            #   有题号兜底后，即使段起点漏了，内容也不会越界到下一题。
            if started and cur and _essay_looks_like_question_number(l, style):
                trailing_segments.append(cur)
                cur = [l]
                continue
            if is_anchor:
                if started and cur:
                    trailing_segments.append(cur)
                cur = []
                started = True
                continue
            if started:
                cur.append(l)
        if started and cur:
            trailing_segments.append(cur)

    blocks: List[Dict[str, Any]] = []
    for k, (qno, sline, _variant) in enumerate(numbers):
        eline = numbers[k + 1][1] if k + 1 < len(numbers) else len(lines)
        raw = lines[sline:eline]
        seg = '\n'.join(raw)

        answer_txt = analysis_txt = ''
        if trailing_block:
            # 按序配对：第 k 题取第 k 段；段数不足则留空并阻断，绝不越界取用
            if k < len(trailing_segments):
                    # 统一走权威切分：解析标记归解析，且不再误命中正文里的"参考答案"
                    _ans_l, _ana_l = _essay_split_answer_analysis(trailing_segments[k])
                    answer_txt = '\n'.join(_ans_l).strip()
                    analysis_txt = '\n'.join(_ana_l).strip()
            stem_and_req = seg
        else:
            # 形态②③：就地配对（题号之后、下一个题号之前找答案锚点）
            ans_pos = None
            for off, l in enumerate(raw):
                if _essay_is_ans_anchor(l.strip()):
                    ans_pos = off
                    break
            stem_and_req = seg
            if ans_pos is not None:
                stem_and_req = '\n'.join(raw[:ans_pos])
                ans_body = raw[ans_pos + 1:]
                # 统一走权威切分：解析标记归解析（用户原话：答案为参考答案，
                # 答案解析为参考答案说明），且不会把答案正文里的"该条参考答案为：…"
                # 误当成解析起点（旧 `_ESSAY_ANSNOTE_RE.search` 就会误命中）。
                _ans_l, _ana_l = _essay_split_answer_analysis(ans_body)
                answer_txt = '\n'.join(_ans_l).strip()
                analysis_txt = '\n'.join(_ana_l).strip()

        # --- 题干 / 要求 拆分 ---
        # 统一走 _split_essay_requirements：支持“要求：”同行、无冒号、
        # 以及原文省略“要求”但“（15分）＋（1）”可判定的历史题。
        stem, requirements = _split_essay_requirements(stem_and_req)
        # 去掉题干里的题号前缀
        stem = re.sub(r'^[ \t　]*(?:\d{1,2}\s*[.．、]|[（(]\s*\d{1,2}\s*[）)])[ \t　]*', '', stem).strip()

        score = _essay_find_score(stem_and_req)
        reasons: List[str] = []
        low_conf = False
        if not score:
            reasons.append('missing_score')
        # 形态①按序配对时，答案段数必须与题目数一致，否则说明有一段答案缺失或多出，
        # 此时不能靠"顺序第 k 段"盲取，必须阻断交人工核对。
        if trailing_block and len(trailing_segments) != len(numbers):
            reasons.append('answer_block_count_mismatch')
        blk: Dict[str, Any] = {
            'question_number': int(qno),
            'content': stem,
            'options': [],
            'answer': answer_txt,
            'analysis': analysis_txt,
            'requirements': requirements,
            'question_type': '简答题',
            'type_confidence': 0.9,
            'format': 'essay',
            'low_confidence': low_conf,
            'blocked': bool(reasons),
            'block_reasons': reasons,
            'score': score if score else 1,
            'suspicious': False,
        }
        blocks.append(blk)

    if blocks:
        blocks[0]['material_text'] = material_text
        blocks[0]['material_titles'] = material_titles
        for i, b in enumerate(blocks):
            b['group_id'] = 0
            b['question_level'] = 2 if len(blocks) > 1 else 1
            b['sort_order'] = i + 1
    return blocks


_INLINE_QNUM_BREAK_RE = re.compile(
    r'(?<=[\u4e00-\u9fff）)】」”"])\s*(\d{2,3})\s*[.．、]\s*(?=[\u4e00-\u9fff“（(])'
)


def _repair_inline_question_breaks(
    text: str, numbers: List[QuestionNumber]
) -> Tuple[str, List[QuestionNumber]]:
    """把被 PDF 抽取吞掉换行的行内题号前补换行（P3-1）。

    实测 2025 多省联考公安卷：Q84 的 D 选项行尾直接粘连
    `…从轻或者减轻处罚85.水岩派出所…`，85 不在行首 → num_dot 不命中 →
    Q85/Q86 整块消失。只在**已确认题号存在间隔**且行内题号严格等于
    「前一题号+1」时动作，避免把正文数字误切。
    """
    if len(numbers) < 2:
        return text, numbers
    lines = text.split('\n')
    changed = False
    for k in range(len(numbers) - 1):
        cur, nxt = numbers[k], numbers[k + 1]
        if nxt.number - cur.number <= 1:
            continue
        expect = cur.number + 1
        for li in range(cur.line_index, min(nxt.line_index, len(lines))):
            for m in _INLINE_QNUM_BREAK_RE.finditer(lines[li]):
                if int(m.group(1)) != expect:
                    continue
                lines[li] = lines[li][:m.start(1)] + '\n' + lines[li][m.start(1):]
                changed = True
                expect += 1
                break
            if expect >= nxt.number:
                break
    if not changed:
        return text, numbers
    repaired = '\n'.join(lines)
    return repaired, extract_question_numbers(repaired, monotonic=True)


def extract_question_blocks(text: str) -> List[Dict[str, Any]]:
    """
    将文本分割为题目块，每个块包含：
    - question_number: 题号
    - content: 题干文本
    - options: 选项列表
    - answer: 答案（从内联标记提取）
    - analysis: 解析
    - question_type: 题型
    """
    # ---- 申论分支（2026-10-01）：非申论文档返回 None，此处行为与改动前完全一致 ----
    _essay_blocks = _parse_essay_document(text)
    if _essay_blocks is not None:
        return _essay_blocks
    # monotonic=True：题目文档题号同样必须严格递增。
    # 真实案例（2017国考第100题）："（1）附近居民（2）维持现场秩序的民警（3）媒体报道的人
    # （4）参与应急的消防人员"是"安全撤离顺序"题的**被打乱子项编号**（A-D 选项引用
    # 这四个序号），却被 paren 模式误判为第1~4题，凭空造出 4 道幽灵题，
    # 同时把真题 1~4 挤成重题号。子项序号（1~4）必然小于当前题号（100），
    # 违反单调性，据此精准过滤。
    numbers = extract_question_numbers(text, monotonic=True)
    if not numbers:
        # A 修复：无题号文档自适应切分（「网友回忆版」等题目无题号前缀的文档）
        return _extract_blocks_unnumbered(text)
    text, numbers = _repair_inline_question_breaks(text, numbers)
    # A 修复：混合形态——题号数远少于「题干尾候选」数（前半无题号+后半有题号）。
    # 0.5 系数：正常有题号文档 stem≈题号数（不触发）；江苏卷 36 题号 vs 82 候选触发。
    _stem_count = _count_stem_lines(text)
    if _stem_count >= 5 and len(numbers) < _stem_count * 0.5:
        return _extract_blocks_unnumbered(text)

    lines = text.split('\n')
    blocks = []
    # P2 回吐缓冲区：上一题剥离出的"节首材料"暂存于此，下一轮作为本题前缀
    pending_spill: List[str] = []
    # P3-2 材料缓冲区：上一题剥离出的共享材料落到本题 material_text
    pending_material: List[str] = []
    # 分节题型索引：必须在循环外预扫描。分节标题行会被 P2 从上一题尾部剥离，
    # 循环内取不到；而"无选项题"的题型判定又恰恰只能依赖它。
    section_marks = _build_section_index(lines)

    for i, qn in enumerate(numbers):
        start_line = qn.line_index
        if i + 1 < len(numbers):
            end_line = numbers[i + 1].line_index
        else:
            end_line = len(lines)

        raw_block = lines[start_line:end_line]

        # ---- 步骤 1：去掉首行题号前缀（只改首行，其余行原样）----
        # 注意 first_nl 是在 block_text 上取的偏移，因此切片也必须在 block_text 上做。
        # 早期版本拿 block_text 的偏移去切 block_text[m.end():] 得到的子串，
        # 偏移错位 m.end() 个字符，首行末尾会多出 "\n[I" 之类的垃圾。
        block_text = '\n'.join(raw_block)
        m = _QNUM_PREFIX_RE.match(block_text)
        if m:
            first_nl = block_text.find('\n')
            if first_nl < 0:
                block_lines = [block_text[m.end():]]
            else:
                head = block_text[m.end():first_nl]
                block_lines = ([head] if head.strip() else []) \
                    + block_text[first_nl + 1:].split('\n')
        else:
            block_lines = list(raw_block)

        # ---- 步骤 2：剥离题干尾部粘连的分节标记（材料头 + 分节指令段）----
        # 返回 (保留行, 溢出行, 溢出类型)。材料留给下一题 material_text，
        # 分节指令后的节首材料留给下一题题干前缀。
        block_lines, spilled, spill_kind = _strip_trailing_material(block_lines)

        # ---- 步骤 3：由剥离后的行**重算**题干，再前置回吐内容 ----
        # ★ 必须在剥离之后重算 content_text。早期版本在步骤 1 就把 content_text
        #   定死，步骤 2 剥离后没有重算，导致 content_text 仍是未剥离的原文 ——
        #   分节指令段照样留在题干里，污染"看起来一点没变"。
        # ★ 回吐语义修正（P4 材料串题）：pending_spill 存放的是**上一题**剥离出的
        #   节首材料，属于本题，本轮作为前缀消费；本轮新剥离的 spilled 存入
        #   pending_spill 留给下一题。旧实现把本轮溢出在同一迭代内前置到当前题，
        #   这是把材料塞进上一题（第 97 题）的直接机制。
        content_text = '\n'.join(block_lines)
        spill_text = '\n'.join(pending_spill).strip()
        if spill_text:
            content_text = f'{spill_text}\n{content_text}'.strip()
        pending_spill = spilled if spill_kind == 'section' else []
        material_text = '\n'.join(pending_material).strip()
        pending_material = spilled if spill_kind == 'material' else []
        block_text = '\n'.join(block_lines)

        # 提取选项
        options = _extract_options(block_lines)

        # 不足4个时从content_text中回退提取
        if len(options) < 4:
            existing_keys = {o['key'] for o in options if isinstance(o, dict)}
            # 匹配A-D开头的行或嵌入式选项
            fallback_re = re.compile(
                r'(?:^|\n)\s*([A-D])\s*[.、．)）]\s*(.+?)(?=\n\s*[A-D]\s*[.、．)）]|\n\n|\n(?:[A-D]\s*[.、．)）])|$)',
                re.DOTALL
            )
            for fm in fallback_re.finditer(content_text):
                k, v = fm.group(1), fm.group(2).strip()
                if k in {'A', 'B', 'C', 'D'} and k not in existing_keys and len(v) > 1:
                    # 清理值中可能混入的下一选项标记
                    v = re.sub(r'\s*[A-D]\s*[.、．)）]\s*.+$', '', v, flags=re.DOTALL).strip()
                    if v:
                        options.append({'key': k, 'value': v})
                        existing_keys.add(k)
                        if len(options) >= 4:
                            break

        # 从content_text中精确移除选项行（使用位置索引避免误删）
        if options and block_lines:
            for line in block_lines:
                stripped = line.strip()
                if re.match(r'^[A-D]\s*[.、．)）]', stripped):
                    idx = content_text.find(line)
                    if idx >= 0:
                        content_text = content_text[:idx] + content_text[idx + len(line):]
        # 移除(单选)/(多选)/[单选]/[多选]等标记
        content_text = re.sub(r'[\[（(]\s*(?:单选|多选|不定项)\s*[\]）)]', '', content_text)
        content_text = re.sub(r'\n{3,}', '\n\n', content_text).strip()

        # P0-fix: 图片选择题（选项是图片本身，文字无 A/B/C/D）。
        # 题干含图片指向词 + 含 IMAGE 占位 + 无文字选项 → 生成占位选项"见图"，
        # 保留图片，避免前端显示"选项缺失"。
        # 关键词覆盖实测语料：图标/示意图/下图/如图/图中/图表/看图（图示）/标志/标识/图形/图片。
        # 真实案例：2017国考题45"下列图示中，不属于法定特种车辆的是"、2018多省题69
        # "在下列交通标志的区域中…可以停车的有"——"图示""标志"是最高频的两种表述，
        # 首版关键词表遗漏导致 20 道图片选择题被判为"选项缺失"。
        if (not options or len(options) < 2) and re.search(r'\[IMAGE:', content_text):
            if re.search(
                r'图标|示意图|下图|如图|图中|图表|看图|图示|标志|标识|图形|图片|'
                r'如上图|如下图所示|所示',
                content_text,
            ):
                options = [
                    {'key': 'A', 'value': '（见图）'},
                    {'key': 'B', 'value': '（见图）'},
                    {'key': 'C', 'value': '（见图）'},
                    {'key': 'D', 'value': '（见图）'},
                ]

        # 提取内联答案
        extracted = extract_answer_from_lines(block_lines)
        answer = extracted.get('answer') if extracted else None
        analysis = extracted.get('analysis') if extracted else None

        # 检测题型（传入 answer 支持多字母答案检测；section_hint 提供分节声明的题型）
        section_hint = _section_type_at(section_marks, start_line)
        qtype, type_confidence = _detect_question_type(content_text, options, answer or '', section_hint)

        # ============ P4：剥离文末推广图/二维码 ============
        # 真实事故（2019 新疆兵团卷第 90 题，末题）：
        #   [IMAGE:72648561_90_0] [IMAGE:72648561_90_1]
        # 挂在最后一题尾部，是文档末尾的推广二维码。它们过不了二维码解码
        # （印刷模糊/带 logo），image_filters 的 block 级规则漏过。
        # 位置规则与内容规则正交：**文末区间的图片无论能否解码一律丢弃**。
        if i == len(numbers) - 1:
            content_text = _strip_trailing_images(content_text)

        block = {
            'question_number': qn.number,
            'content': content_text.strip(),
            'options': options,
            'answer': answer,
            'analysis': analysis,
            'question_type': qtype,
            'type_confidence': type_confidence,
            'format': qn.format_type,
        }
        if material_text:
            block['material_text'] = material_text
        blocks.append(block)

    # 末题之后出现的材料头/材料段没有后继题可挂，作为 orphan 材料留在末题上，
    # 不能随循环结束丢弃（case_04：Q97 后的「（十）/98－100」）。
    if pending_material and blocks:
        orphan = '\n'.join(pending_material).strip()
        existing = blocks[-1].get('material_text')
        blocks[-1]['material_text'] = (
            f'{existing}\n{orphan}' if existing else orphan
        )

    return _mark_and_split_suspected(blocks)


# 行首题号（用于检测题块内部是否混入其他题号）
# 必须带 MULTILINE：findall 逐块扫描正文时，^ 需匹配每一行行首而非仅整段开头
_INNER_QN_LINE = re.compile(r'^\s*(\d{1,3})\s*[．.、]', re.M)


def _mark_and_split_suspected(blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """串题检测：标记可疑（主）+ 自动二次切分（辅）。

    背景
    ----
    PDF 曾因 ``extract_tables()`` 与 ``extract_text()`` 重复拼接导致全文翻倍，
    单调性过滤丢弃了重复题号却把重复文本留在题块内 → 一道题吞掉后续多道题。
    该根因已在上游修复，但历史脏数据、以及其他成因（如答案段混入正文）
    仍可能产生「块内含多个题号」的题块，必须在切分层兜底。

    策略（按用户决策：以标记可疑为主）
    ----------------------------------
    1. **主**：任何块内出现除自身以外的题号，一律打 ``suspicious=True`` 并写明原因，
       交由教师在预览页用「逐题删除」处理 —— 宁可标记，也不错切。
    2. **辅**：仅当内部题号**严格递增且互不重复**、且首行恰为本块自身题号时，
       才自动二次切分。条件不满足则只标记、不动内容。

    为什么不放宽 monotonic
    ----------------------
    ``extract_question_numbers(monotonic=True)`` 的单调性是防止「答案段题号被
    误当作新题」的关键（曾有 2017 国考第 100 题幽灵题的教训）。放宽会重引入该缺陷。

    Returns
    -------
    切分后的题块列表（顺序与输入一致，可能因二次切分而变长）
    """
    if not blocks:
        return blocks

    out: List[Dict[str, Any]] = []
    for b in blocks:
        content = b.get('content') or ''
        qn = b.get('question_number')
        qn_txt = str(qn) if qn is not None else None
        inner = _INNER_QN_LINE.findall(content)
        others = [q for q in inner if q != qn_txt]
        if not others:
            b.setdefault('suspicious', False)
            out.append(b)
            continue

        uniq_others = sorted({int(q) for q in others})
        b['suspicious'] = True
        b['suspicious_reason'] = (
            f"块内混入 {len(uniq_others)} 个其他题号: {uniq_others[:8]}"
        )

        # --- 辅策略：安全条件下自动二次切分 ---
        nums = [int(q) for q in inner]
        qn_int: Optional[int] = None
        if qn is not None:
            try:
                qn_int = int(qn)
            except (TypeError, ValueError):
                qn_int = None
        safe = (
            qn_int is not None
            and len(set(nums)) == len(nums)
            and all(nums[i] < nums[i + 1] for i in range(len(nums) - 1))
            and bool(nums)
            and nums[0] == qn_int
        )
        if not safe:
            out.append(b)
            continue

        lines_c = content.split('\n')
        positions: List[tuple] = []
        for i, ln in enumerate(lines_c):
            m = _INNER_QN_LINE.match(ln)
            if m:
                positions.append((i, int(m.group(1))))
        subs: List[Dict[str, Any]] = []
        for k, (li, sq) in enumerate(positions):
            end = positions[k + 1][0] if k + 1 < len(positions) else len(lines_c)
            seg = '\n'.join(lines_c[li:end]).strip()
            if not seg:
                continue
            sub_opts = _extract_options([str(x) for x in seg.split('\n')])
            subs.append({
                'question_number': sq,
                'content': seg,
                'options': sub_opts,
                'answer': None,          # 答案/解析需在匹配阶段重新归属
                'analysis': None,
                'question_type': None,
                'type_confidence': 0.0,
                'format': b.get('format'),
                'suspicious': False,
                'recovered_from': qn,     # 记录来源题块，便于回溯
            })
        if len(subs) >= 2:
            b['suspicious'] = True
            b['suspicious_reason'] += f"；已自动二次切分为 {len(subs)} 个子题"
            b['split_into'] = [s['question_number'] for s in subs]
            out.extend(subs)
        else:
            out.append(b)

    return out


# [IMAGE:xxx] 占位符
_IMAGE_MARKER_RE = re.compile(r'\[IMAGE:[^\]\s]+\]')
# A/B/C/D 选项行（行首）
_OPTION_LINE_RE = re.compile(r'^\s*[A-H]\s*[.、．)）]')


def _strip_trailing_images(content: str) -> str:
    """剥离**最后一道题**题干中、位于最后一个选项行之后的图片占位符。

    判定依据（结构性而非猜测）：
      - 该题是全文最后一块，其后不再有任何题号
      - 图片标记出现在最后一个 A-H 选项行之后
    → 说明这些图不属于题目本身，而是文档页尾的推广位/二维码。

    正常题目的图片都在选项行**之前**（题干图），不受影响。
    真实案例："[IMAGE:72648561_90_0] [IMAGE:72648561_90_1]"
    """
    if not content or '[IMAGE:' not in content:
        return content
    lines = content.split('\n')
    last_opt = -1
    for i, ln in enumerate(lines):
        if _OPTION_LINE_RE.match(ln):
            last_opt = i
    if last_opt < 0:
        # 没有可识别的选项行 → 无法用结构判断，保守不动
        return content
    for i in range(len(lines) - 1, last_opt, -1):
        if _IMAGE_MARKER_RE.search(lines[i]):
            lines[i] = _IMAGE_MARKER_RE.sub('', lines[i]).rstrip()
    return '\n'.join(lines)


def _extract_options(lines: List[str]) -> List[Dict[str, str]]:
    """从文本行中提取选项，返回 [{key:'A',value:'...'}, ...]"""
    options = []
    # 模式1+2合并: 逐行扫描，支持同行多选项和逐行单选项
    for line in lines:
        if len(options) >= 4:
            break  # 保护：最多提取4个选项(A-D)，防止重复提取
        stripped = line.strip()
        if not stripped:
            continue
        # 检测同行是否有多个选项标记 (A.xxx B.xxx)
        markers = re.findall(r'([A-D])\s*[.、．、．)]\s*', stripped)
        if len(markers) >= 2:
            # 按选项标记分割
            parts = re.split(r'(?=[A-D]\s*[.、．、．)])', stripped)
            for part in parts:
                part = part.strip()
                if part:
                    m = re.match(r'([A-D])\s*[.、．、．)]\s*(.+)', part)
                    if m:
                        key = m.group(1)
                        val = re.sub(r'[;；\s]+$', '', m.group(2).strip())
                        if val:
                            options.append({'key': key, 'value': val})
        else:
            # 单行单选项
            m = re.match(r'^\s*([A-D])\s*[.、．、．)]\s*(.+)', stripped)
            if m:
                key = m.group(1)
                val = re.sub(r'[;；\s]+$', '', m.group(2).strip())
                if val:
                    options.append({'key': key, 'value': val})

    # L2 段落回退：L1结果不足2个时，扫描连续段落查找选项
    if len(options) < 2:
        full_text = '\n'.join(lines)
        # 宽松匹配：每行一个选项 A-D
        loose_matches = re.findall(
            r'(?:^|\n)\s*([A-D])\s*[.、．)）]\s*(.+?)(?=\n\s*[A-D]\s*[.、．)）]|\n\n|\Z)',
            full_text, re.DOTALL
        )
        existing_keys = {o.get('key') for o in options}
        for key, val in loose_matches:
            if key not in existing_keys and len(val.strip()) > 0:
                # 清理：截断到下一个选项标记之前
                val = re.sub(r'\s*[A-D]\s*[.、．)）]\s*.+$', '', val, flags=re.DOTALL).strip()
                if val:
                    options.append({'key': key, 'value': val})
                    existing_keys.add(key)
                    if len(options) >= 4:
                        break

    # L3 记录：L1+L2后仍不足2个
    if len(options) < 2:
        logger.warning(f"[options] 仅提取 {len(options)} 个选项，无法自动修复，保留原始结果")
    options = _split_image_only_options(options)
    return options


_OPTION_IMAGE_TOKEN_RE = re.compile(r'\[IMAGE:[^\]\s]+\]|<img\b[^>]*>', re.IGNORECASE)


def _split_image_only_options(options: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """处理“一个选项里塞了多张图”的 PDF 行。

    仅当选项去图后几乎无文字、且总图数 2–4 时，按出现顺序还原为 A–D；
    已经是“4 个选项各 1 图”的题不动，避免把正确选项结构重建成同义项。
    """
    if not options:
        return options
    tokens: List[str] = []
    has_text = False
    for opt in options:
        value = str(opt.get('value', ''))
        found = _OPTION_IMAGE_TOKEN_RE.findall(value)
        tokens.extend(found)
        residual = _OPTION_IMAGE_TOKEN_RE.sub('', value)
        residual = re.sub(r'[\s;；,，。.、]+', '', residual)
        if residual:
            has_text = True
    if has_text or not (2 <= len(tokens) <= 4):
        return options
    # 已是 A–D 各一张图：结构正确，禁止重建。
    if len(options) == 4 and all(
            len(_OPTION_IMAGE_TOKEN_RE.findall(str(o.get('value', '')))) == 1 for o in options):
        return options
    return [{'key': chr(65 + i), 'value': token} for i, token in enumerate(tokens)]


# ============ 题型归一化映射 ============

# 仅保留4种标准类型：单选题、多选题、论述题、写作题
VALID_QUESTION_TYPES = ['单选题', '多选题', '论述题', '写作题']

# 旧类型 → 新标准类型映射
TYPE_NORMALIZE_MAP = {
    '单选题': '单选题', '选择题': '单选题', '单选': '单选题',
    '多选题': '多选题', '不定项': '多选题', '多选': '多选题',
    '论述题': '论述题', '简答题': '论述题', '案例分析题': '论述题',
    '无': '论述题', '填空题': '论述题',
    '写作题': '写作题', '作文': '写作题', '应用文': '写作题',
    # 判断题保持独立，不再映射为单选题
}

# 题型徽章颜色映射（供前端使用）
TYPE_BADGE_COLORS = {
    '单选题': '#409EFF',   # 蓝色
    '多选题': '#67C23A',   # 绿色
    '判断题': '#8B5CF6',   # 紫色
    '论述题': '#E6A23C',   # 橙色
    '写作题': '#F56C6C',   # 红色
}


def normalize_type_name(type_name: str) -> str:
    """将任意题型名称归一化为4种标准类型之一"""
    if not type_name:
        return '论述题'  # 默认
    # 精确匹配优先
    if type_name in TYPE_NORMALIZE_MAP:
        return TYPE_NORMALIZE_MAP[type_name]
    # 模糊匹配：包含关键词
    for old, new in TYPE_NORMALIZE_MAP.items():
        if old in type_name:
            return new
    return '论述题'  # 无法识别 → 默认论述题


# ============ 题型识别关键词工程 ============

# 多选题判定关键词（仅在有选项的前提下生效）
MULTI_CHOICE_KEYWORDS = [
    '多选', '多项选择', '不定项', '不定项选择',
    '两项以上', '三项以上', '四项以上', '2项以上', '3项以上', '4项以上',
    '至少两项', '至少三项', '至少两个', '至少三个', '至少选择两个',
    '两个以上', '多个选项', '有几项', '正确的有几项', '符合的有几项',
    '哪些', '下列哪些', '哪些是', '哪些属于',
    '属于.*的有', '包括.*的有', '符合.*的有',
    '正确的有', '错误的有', '正确的包括', '错误的包括',
    '正确的组合', '正确的搭配', '全部正确的是', '均正确的',
    '下列说法正确的有', '下列说法错误的有',
]

# 写作题判定关键词（无选项时生效，优先于论述关键词）
WRITING_KEYWORDS = [
    '作文', '写作', '大作文', '小作文', '应用文', '议论文', '申论写作', '公文',
    '写一篇', '写一段', '写一篇文章', '写一篇短文', '写一篇作文',
    '题目自拟', '自拟标题', '自选角度', '结合材料', '联系实际',
    '不少于', '不超过', '以.*为题', '以.*为话题', '围绕.*写',
    '请以.*为题', '请根据.*写', '撰写', '拟写',
]

# 论述题/简答题判定关键词（无选项且非写作时生效）
ESSAY_KEYWORDS = [
    '论述', '简述', '简答', '分析', '综合分析', '说明', '谈谈', '谈一谈',
    '阐述', '论证', '为什么', '如何理解', '怎样理解', '试述', '试析',
    '评价', '评析', '原因', '意义', '影响', '作用', '措施', '对策', '建议',
    '概括', '归纳', '总结', '指出', '比较', '谈谈你的看法', '谈谈你的理解',
    '你怎么看', '请分析', '请说明', '请阐述', '简述理由', '简要说明',
]


def count_options(content: str, options) -> int:
    """
    统计选项数量（单一事实来源）。

    - 优先使用传入的 options（list / dict / JSON 字符串）
    - 为空时从题干文本扫描 A-H 选项标记（行首 + 内联），解决 OCR 文本内联选项漏检，
      从而避免"有选项的选择题"被误判为论述题。
    """
    # 1. 传入的 options
    if options:
        if isinstance(options, (list, tuple)):
            valid = [o for o in options if o]
            if valid:
                return len(valid)
        elif isinstance(options, dict):
            valid_keys = [k for k, v in options.items() if v]
            if valid_keys:
                return len(valid_keys)
        elif isinstance(options, str):
            import json
            try:
                parsed = json.loads(options)
                return count_options(content, parsed)
            except (json.JSONDecodeError, TypeError):
                pass

    # 2. 文本扫描（行首 + 内联），A-H
    if content:
        text = content
        # 行首标记：A. / A、 / A． / A) / A） / A: / A：
        markers = re.findall(r'(?:^|[\n；;])\s*([A-H])\s*[.、．)）:：]', text, re.MULTILINE)
        if len({m.upper() for m in markers}) < 2:
            # 内联标记：'A. xxx B. xxx' / 'A、xxx B、xxx'
            markers = re.findall(r'([A-H])\s*[.、．)）:：]\s*\S', text)
        distinct = {m.upper() for m in markers}
        if len(distinct) >= 2:
            return len(distinct)
    return 0


def _judge_option_text(o: Any) -> str:
    """把选项（str / dict）归一化为纯文本，供题型判定使用。"""
    if o is None:
        return ''
    if isinstance(o, dict):
        s = o.get('value') or o.get('text') or o.get('label') or ''
    else:
        s = o
    s = UTB_PATTERN.sub('', str(s)).strip()
    s = re.sub(r'^[A-H]\s*[.、．)）\]]\s*', '', s).strip()
    return s


# 判断题的"判断对"选项特征
_JUDGE_OPTION_TOKENS = ('正确', '错误', '对', '错', '√', '×', 'TRUE', 'FALSE')
_JUDGE_ANSWER_TOKENS = {'对', '错', '正确', '错误', '√', '×', 'T', 'F', 'TRUE', 'FALSE'}

# 主观题关键词（P3 收窄：不再用"文本长度"当题型信号）
_WRITING_KW = ('作文', '写作', '撰写', '写一篇', '写一段', '议论文', '申论',
               '应用文', '自拟标题', '题目自拟', '不少于', '字左右', '请以', '为题写')
_ESSAY_KW = ('论述', '试述', '评析', '阐述', '论证', '如何理解', '怎样理解',
             '谈谈你的看法', '谈谈你的理解', '综合分析', '评价并')
_SHORT_ANSWER_KW = ('简述', '简答', '列举', '概括', '归纳', '指出', '说明理由')
_FILL_BLANK_KW = ('填空', '横线处', '划线处', '括号内', '内填写')
_MULTI_KW = ('多选', '多项选择', '不定项', '正确的有', '错误的有',
             '正确的包括', '错误的包括', '至少两个', '至少两个以上', '两个以上')

# 图表/流程图指示词（B-3）：题干含这些词且选项≥3 的题按图表单选/多选判定，
# 防止答案被错位配对成「对/错」时误判为判断题（判断题只有 2 个选项，不冲突）
_CHART_KW = ('如图', '下图', '图中', '下表', '上图', '图表', '示意图', '折线图',
             '柱状图', '流程图', '图示', '看图', '统计图', '饼图')


def _detect_question_type(content: str, options: List[str], answer: str = '',
                          section_hint: str = '') -> tuple[str, float]:
    """题型分类器（P3 重写：由加权投票改为**规则优先级**）。

    返回 (type_name, confidence)

    为什么重写
    ----------
    旧实现是 7 个维度的**加权累加**，各维度分数互相叠加、互相抵消，
    同一份证据会被重复计分，且最终用 max() 决胜 —— dict 顺序即优先级，
    "谁先写进字典谁赢"。实测后果：
      - 「有 4 个选项但选项解析失败」的题 opt_count=0，
        落入 `opt_count==0 → 论述题+2, 简答题+2` 的平局，靠 dict 顺序
        判成"论述题"（30 份真实语料 76 道）；
      - 题干里混入"二、多项选择题"（P2 修复前的分节污染）会被
        MULTI_CHOICE_KEYWORDS 加 6 分，把单选题误判成多选题；
      - `text.length > 200 → 写作题` 这类长度阈值与题型无因果关系。

    新实现按**结构硬约束**逐层判定，命中即返回，不再累加：
      L1 有选项 → 答案字母数是唯一依据（1 个=单选，≥2 个=多选）
      L2 有选项 + 选项为判断对 + 答案为判断词 → 判断题
      L3 无选项 → 按题型关键词细分（写作 > 论述 > 简答 > 填空）
      L4 以上均无 → 保守兜底 + 低置信度（供 need_review 标记）
    """
    content_text = content or ''
    # 题型判定前先剥掉分节指令段/材料头，防止它们污染关键词信号
    # （P2 已把它们从题干里剥离，这里是双保险：OCR/Excel 路径可能绕过 P2）
    clean_content = _SECTION_DIRECTIVE_RE.sub(' ', content_text)
    clean_content = re.sub(
        r'(?:根据|阅读)(?:以下|下面)[^\n]{0,20}?回答[ \t]*(?:第)?\s*\d+[ \t]*[-~\u2014\uff0d\u81f3][ \t]*\d+[ \t]*题',
        ' ', clean_content)

    cleaned_options = []
    for o in (options or []):
        t = _judge_option_text(o)
        if t:
            cleaned_options.append(t)
    opt_count = len(cleaned_options)

    # 答案归一化：只保留 A-D 字母（中文数字答案在别处已转阿拉伯）
    ans = UTB_PATTERN.sub('', str(answer or '')).strip().upper()
    letters = ''.join(sorted(set(ch for ch in ans if ch in 'ABCD')))
    n_letter = len(letters)
    is_judge_answer = ans in _JUDGE_ANSWER_TOKENS

    # ---------- L2：判断题（结构特征最明确，先判）----------
    if opt_count == 2:
        has_pos = any(('正确' in t) or (t.strip() == '对') for t in cleaned_options)
        has_neg = any(('错误' in t) or (t.strip() == '错') for t in cleaned_options)
        if (has_pos and has_neg) or is_judge_answer:
            return '判断题', 0.95

    # ---------- L1：有选项 → 答案字母数是唯一依据 ----------
    if opt_count >= 2:
        # B-3：图表/流程图题优先。题干含图表指示词且选项≥3 时按答案字母
        # 判单选/多选，不被错位答案的「对/错」信号误导成判断题。
        if opt_count >= 3 and any(k in clean_content for k in _CHART_KW):
            return ('多选题', 0.95) if n_letter >= 2 else ('单选题', 0.85)
        if is_judge_answer:
            return '判断题', 0.90
        if n_letter >= 2:
            return '多选题', 0.95
        if n_letter == 1:
            return '单选题', 0.95
        # 答案缺失：题干关键词降级
        if any(k in clean_content for k in _MULTI_KW):
            return '多选题', 0.70
        if '判断' in clean_content or '对错' in clean_content:
            return '判断题', 0.70
        # 有 4 个以上选项却给不出答案 → 保守按单选，置信度低，交给人工复核
        return ('单选题' if opt_count <= 4 else '多选题'), 0.40

    # ---------- L1.5：分节声明的题型（仅对无选项题生效）----------
    # 判断题在真题里普遍以"陈述句 +（  ）"呈现，本身没有选项，题块层面
    # 与主观题无法区分。此时题块自身无任何信号，只能、也只应采用分节声明。
    # 有选项的题不在此处理 —— 选项结构是强于分节标题的证据。
    if section_hint and opt_count < 2:
        if section_hint == '判断题':
            return '判断题', 0.90
        # 主观题分节：分节声明比题干关键词更可信（题干里可能只是引用了"简述"二字）
        if section_hint in ('简答题', '论述题', '写作题', '填空题',
                            '案例分析题', '情景分析题', '材料题'):
            return section_hint, 0.85

    # ---------- L3：无选项 → 主观题，按关键词细分 ----------
    has = lambda kws: any(k in clean_content for k in kws)  # noqa: E731
    if has(_WRITING_KW):
        return '写作题', 0.90
    if has(_FILL_BLANK_KW):
        return '填空题', 0.85
    if has(_ESSAY_KW):
        return '论述题', 0.85
    if has(_SHORT_ANSWER_KW):
        return '简答题', 0.85
    if is_judge_answer:
        return '判断题', 0.90
    # 答案本身是长文本（参考答案式主观题）
    if len(ans) > 20:
        return '简答题', 0.70

    # ---------- L4：兜底 ----------
    # 说明：0 选项 + 无任何题型关键词的题，绝大多数是"情景分析题/材料题"
    #   （题干整体是一张图，选项也在图里）。旧实现判成"论述题"，
    #   新实现判成"简答题"并给低置信度，由 need_review 引导教师复核。
    return '简答题', 0.40

# ============ 答案一致性校验（静默错答检测） ============

def _norm_answer_letters(answer: Any) -> str:
    """归一化答案为排序去重的字母串（'C,A' / 'ca' → 'AC'）；无有效字母返回 ''。"""
    if not answer:
        return ''
    s = re.sub(r'[^A-Da-d]', '', str(answer).upper())
    return ''.join(sorted(set(s)))


def _declared_answer_in_analysis(analysis: Any) -> str:
    """从解析正文中提取"本题正确答案"的权威声明；无声明返回 ''。

    按权威性依次尝试：题头声明 → 结论声明（排除干扰项前缀）→ 显式答案标签。
    与 extract_answer_from_lines 的优先级保持一致，确保校验口径与解析口径同源。
    """
    if not analysis:
        return ''
    text = str(analysis)

    # 1) 题头声明："## 79、正确答案是：C" / "79. 答案：B"
    for line in text.split('\n')[:3]:
        s = line.strip()
        if not s or len(s) > 60:
            continue
        m = _BLOCK_HEADER_ANSWER_RE.match(s)
        if m:
            v = _norm_answer_letters(canonical_answer(m.group(1)))
            if v:
                return v

    # 2) 结论声明："故正确答案为C"（取末位，跳过"看似选D"这类干扰项）
    concl = _pick_conclusion_answer(text)
    if concl:
        return _norm_answer_letters(concl)

    # 3) 显式答案标签："答案：C" / "【答案】C"
    m = re.search(r'(?:【\s*答案\s*】|\s答案\s*[：:：])\s*([A-Da-d]{1,4})(?![A-Za-z])', text)
    if m:
        return _norm_answer_letters(canonical_answer(m.group(1)))

    return ''


def detect_answer_conflicts(questions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """检测 answer 字段与解析正文中显式声明答案之间的矛盾（静默错答）。

    为什么必须有这道门禁：
      「答案存在」不等于「答案正确」。字段完整率检查对**错答案完全免疫**——
      一道题有答案就能通过完整率校验，哪怕这个答案是从干扰项或下一题里取错的。
      实测（20 份真实试卷 / 1929 题）在完整率 100% 的同时存在 17 处此类损坏。

    处置：不在此处自动改写答案（源数据可能自相矛盾，如"故正确答案为AC。
    但是本题为单选"这类），而是显式上报，交 need_confirm_items 走人工复核。
    这样冲突从"不可见"变为"可见、可定位、可复核"，成为可持续门禁维度。
    """
    conflicts: List[Dict[str, Any]] = []
    for q in questions or []:
        ans = _norm_answer_letters(q.get('answer'))
        if not ans:
            continue
        # 兼容两种字段名：解析器内部用 analysis，API 入库层用 answer_analysis
        analysis = q.get('analysis') or q.get('answer_analysis') or ''
        declared = _declared_answer_in_analysis(analysis)
        if declared and declared != ans:
            conflicts.append({
                'question_number': q.get('question_number'),
                'answer': ans,
                'declared_in_analysis': declared,
                'reason': f'答案字段为 {ans}，但解析正文声明为 {declared}',
            })
    return conflicts


# ============ 智能匹配主入口（分离导入） ============

@dataclass
class MatchResult:
    """匹配结果"""
    match_rate: float                    # 匹配率 0.0~1.0
    matched_count: int                   # 匹配成功数
    total_questions: int                 # 题目总数
    questions: List[Dict[str, Any]]      # 匹配后的题目列表
    unmatched_question_numbers: List[int]  # 未匹配的题号
    extra_answer_numbers: List[int]      # 多余的答案题号
    analysis_count: int                  # 含解析的题目数
    strategy_used: str                   # 使用的策略描述
    details: Dict[str, Any] = field(default_factory=dict)


def llm_match_questions_answers(
    questions_text: str,
    answers_text: str,
    question_blocks: List[Dict[str, Any]],
    paper_name: str = ''
) -> Dict[int, Dict[str, Optional[str]]]:
    """
    LLM智能匹配兜底方案。
    当传统规则匹配率 < 99% 时调用，使用大模型理解复杂答案格式。

    参数：
    - questions_text: 题目文档原文
    - answers_text: 答案文档原文
    - question_blocks: 已提取的题目块列表
    - paper_name: 试卷名称

    返回：{题号: {'answer': 'A', 'analysis': '...'}}
    """
    import json as _json

    # 构建LLM请求
    question_summaries = []
    for b in question_blocks[:100]:  # 最多处理100题
        qn = b.get('question_number', 0)
        content = b.get('content', '')[:200]
        options = b.get('options', [])
        opt_str = ' '.join(
            f"{o.get('key', '')}. {o if isinstance(o, str) else o.get('value', '')}"[:50]
            for o in (options if isinstance(options, list) else [])
        ) if options else ''
        question_summaries.append(f"第{qn}题: {content} {opt_str}")

    prompt = f"""你是一个公安联考题库的智能答案匹配助手。以下是题目文档和答案文档的内容。

**题目文档关键信息（前100题）：**
{chr(10).join(question_summaries[:50])}

**答案文档（前3000字符）：**
{answers_text[:3000]}

请分析答案文档中每道题的正确答案，输出JSON格式。如果答案文档中有"故本题答案为X"、"故正确答案为X"、"答案为X"等表述，提取对应的选项字母。
对于对错型单选题，"对/正确/是"对应A，"错/错误/否"对应B。

请严格按以下JSON格式输出（只输出JSON，不要其他文字）：
{{"matches": [{{"number": 1, "answer": "D"}}, {{"number": 2, "answer": "C"}}], "notes": "匹配说明"}}

如果无法确定某题的答案，不要包含该题。"""

    try:
        import requests
        from ..core.config import settings

        llm_url = getattr(settings, 'LLM_API_URL', None) or 'http://localhost:8080/api/v1/chat'
        llm_key = getattr(settings, 'LLM_API_KEY', None) or ''

        response = requests.post(
            llm_url,
            headers={
                "Authorization": f"Bearer {llm_key}",
                "Content-Type": "application/json"
            },
            json={
                "messages": [
                    {"role": "system", "content": "你是公安联考题库答案匹配助手，只输出JSON格式的匹配结果。"},
                    {"role": "user", "content": prompt}
                ]
            },
            timeout=60
        )

        if response.status_code == 200:
            result = response.json()
            content = result.get('content', '') or result.get('reply', '') or result.get('message', {}).get('content', '')
            # 尝试从回复中提取JSON
            json_match = re.search(r'\{[\s\S]*"matches"[\s\S]*\}', str(content))
            if json_match:
                data = _json.loads(json_match.group(0))
                matches = data.get('matches', [])
                result_map = {}
                for m in matches:
                    num = m.get('number')
                    ans = str(m.get('answer', '')).upper().strip()
                    if num and ans and all(c in "ABCD" for c in str(ans)):
                        result_map[num] = {'answer': ans, 'analysis': f'[LLM智能匹配] {answers_text[:500]}'}
                logger.info(f"LLM匹配成功: {len(result_map)} 题")
                return result_map
            else:
                logger.warning(f"LLM响应中未找到JSON: {str(content)[:200]}")
        else:
            logger.warning(f"LLM API返回非200: {response.status_code}")
    except ImportError:
        logger.warning("requests库未安装，LLM匹配不可用")
    except Exception as e:
        logger.warning(f"LLM匹配失败: {e}")

    return {}


def _merge_answer_entry(answer_map: Dict[int, Dict[str, Optional[str]]],
                        num: int, ans_data: Dict[str, Optional[str]]) -> None:
    """策略间答案条目"字段级互补"合并。

    修复案例：先执行的"题号分段解析"产出 {answer:'A', analysis:None}，
    其后"嵌入式答案提取"携带完整 full_block 解析却因 `num in answer_map`
    守卫被整体丢弃 → 答案对而解析全空（真实案例 2016江西 解析缺失）。

    规则：
      - 新号直接写入；
      - 已有条目缺 answer 时补齐；
      - analysis 取更长者（解析宁多勿缺）。
    """
    if not isinstance(ans_data, dict):
        return
    prev = answer_map.get(num)
    if prev is None or not isinstance(prev, dict):
        answer_map[num] = ans_data
        return
    if not prev.get('answer') and ans_data.get('answer'):
        prev['answer'] = ans_data['answer']
    new_analysis = str(ans_data.get('analysis') or '')
    old_analysis = str(prev.get('analysis') or '')
    if len(new_analysis) > len(old_analysis):
        prev['analysis'] = ans_data['analysis']


def smart_match_questions_answers(
    questions_text: str,
    answers_text: str,
    paper_name: str = '',
    filename_hint: float = 0.0,
) -> MatchResult:
    """
    智能匹配题目和答案（分离导入主入口）。

    策略链（按优先级降级）：
    1. 题号分段解析匹配（主要策略，增强版）
    2. 嵌入式答案提取（"故本题答案为D"等）
    3. 连续答案序列匹配（含增强纯序列）
    4. 内联答案提取
    5. 增强纯序列位置匹配（无题号场景——修复0%匹配率问题）
    6. 宽松正则全局匹配
    7. 位置兜底匹配
    8. LLM智能匹配兜底（仅前7级<99%时触发）
    """
    strategies = []

    # ===== 预处理：噪声过滤 =====
    questions_text = ContentCleaner.clean_text(questions_text)
    answers_text = ContentCleaner.clean_text(answers_text)

    if not questions_text.strip():
        return MatchResult(
            match_rate=0.0, matched_count=0, total_questions=0,
            questions=[], unmatched_question_numbers=[], extra_answer_numbers=[],
            analysis_count=0, strategy_used='题目文本为空',
            details={}
        )

    # ===== 策略1: 题号分段解析（增强版） =====
    question_blocks = extract_question_blocks(questions_text)
    answer_map = parse_answer_text_to_map(answers_text)

    if answer_map:
        strategies.append('题号分段解析')

    # ===== 策略2: 嵌入式答案提取（针对"故本题答案为D"等格式） =====
    embedded_map = _extract_embedded_answers(answers_text)
    if embedded_map:
        strategies.append(f'嵌入式答案提取({len(embedded_map)}题)')
        for num, ans_data in embedded_map.items():
            _merge_answer_entry(answer_map, num, ans_data)

    # ===== 策略3: 连续答案序列补充 =====
    seq_map = parse_answer_sequence(answers_text)
    if seq_map:
        strategies.append('连续答案序列')
        for num, ans_data in seq_map.items():
            _merge_answer_entry(answer_map, num, ans_data)

    # ===== 策略4: 从题目文本提取内联答案 =====
    inline_from_q = _extract_inline_answers(questions_text)
    if inline_from_q:
        strategies.append('题目内联答案')
        for num, ans_data in inline_from_q.items():
            _merge_answer_entry(answer_map, num, ans_data)

    # ===== 策略5: 检测两文本相似度，高相似度时从答案文件提取内联答案 =====
    sim = compute_text_similarity(questions_text, answers_text)
    if sim > 0.6:  # 降低阈值以覆盖更多场景
        inline_from_a = _extract_inline_answers(answers_text, exclude_paren_bracket=True)
        if inline_from_a:
            strategies.append('答案文件内联答案')
            for num, ans_data in inline_from_a.items():
                _merge_answer_entry(answer_map, num, ans_data)

    # ===== 执行匹配 =====
    matched_count = 0
    analysis_count = 0
    no_answer_nums = []
    answer_keys_used = set()

    for block in question_blocks:
        q_num = block['question_number']
        ans_entry = answer_map.get(q_num)

        if ans_entry and ans_entry.get('answer'):
            ans = ans_entry['answer']
            _is_choice = block_accepts_letter_answer(block)
            # ---- 无选项题（判断题/主观题）绝不允许落 A/B/C/D ----
            # 真实事故：判断题没有 A/B 选项，答案却被写成字母，既无法判分，
            # 也会让教师在题目管理里看到与题干无关的假答案。
            # 改为从解析结论直读"正确/错误"；读不到就留空，交 need_review 复核。
            if not _is_choice:
                _verdict = judge_verdict_from_text(ans_entry.get('analysis') or '')
                if not _verdict:
                    # ans_entry 里的 analysis 可能被前序策略截断/替换，
                    # 回落按题号直接从答案文本取整段再判一次。
                    _verdict = judge_verdict_from_text(answer_region_for(answers_text, q_num))
                if _verdict:
                    block['answer'] = _verdict
                    matched_count += 1
                    answer_keys_used.add(q_num)
                if ans_entry.get('analysis') and len(str(ans_entry['analysis'])) > 10:
                    block['analysis'] = ans_entry['analysis']
                    analysis_count += 1
            else:
                if ans in CN_ANSWER_MAP:
                    ans = CN_ANSWER_MAP[ans]
                if all(c in "ABCD" for c in str(ans)):
                    block['answer'] = ans
                    matched_count += 1
                    answer_keys_used.add(q_num)
                if ans_entry.get('analysis') and len(str(ans_entry['analysis'])) > 10:
                    block['analysis'] = ans_entry['analysis']
                    analysis_count += 1
        else:
            # 无选项题（判断题/主观题）：宽松字母搜索一律拒绝。
            # 真实事故：判断题 81–90 被宽松重试灌入 C/D/D/B 假答案。
            # 改为从该题答案段直读"正确/错误"；读不到就留空交 need_review。
            if not block_accepts_letter_answer(block):
                _region = answer_region_for(answers_text, q_num)
                _verdict = judge_verdict_from_text(_region)
                if _verdict:
                    block['answer'] = _verdict
                    matched_count += 1
                    answer_keys_used.add(q_num)
                    if len(_region) > 10:
                        block['analysis'] = _region
                        analysis_count += 1
                else:
                    no_answer_nums.append(q_num)
            else:
                # 宽松重试：在答案文本中全局搜索该题号的答案
                retry_ans = _loose_answer_search(answers_text, q_num)
                if retry_ans:
                    block['answer'] = retry_ans
                    matched_count += 1
                    answer_keys_used.add(q_num)
                else:
                    no_answer_nums.append(q_num)

    # 多余答案
    extra_nums = [n for n in answer_map if n not in answer_keys_used and answer_map[n].get('answer')]

    # ===== 策略5: 增强纯序列位置匹配（修复无题号0%问题） =====
    # Always attempt enhanced pure sequence as supplement (Fix 3)
    pure_seq_map = _match_pure_sequence_enhanced(answers_text, len(question_blocks))
    if pure_seq_map:
        strategies.append(f'增强纯序列匹配({len(pure_seq_map)}题)')
        for num, ans_data in pure_seq_map.items():
            _merge_answer_entry(answer_map, num, ans_data)
        # 重新执行匹配
        for block in question_blocks:
            q_num = block['question_number']
            if not block.get('answer') and q_num in answer_map:
                ans_entry = answer_map[q_num]
                # 判断题/无选项题禁止接受字母答案（见 block_accepts_letter_answer）
                if (ans_entry and ans_entry.get('answer')
                        and block_accepts_letter_answer(block)
                        and all(c in "ABCD" for c in str(ans_entry.get("answer", "")))):
                    block['answer'] = ans_entry['answer']
                    matched_count += 1
                    answer_keys_used.add(q_num)
                    if q_num in no_answer_nums:
                        no_answer_nums.remove(q_num)
                if ans_entry.get('analysis') and len(str(ans_entry['analysis'])) > 0:
                        block['analysis'] = ans_entry['analysis']
                        analysis_count += 1

    # ===== 策略6: 位置兜底匹配 =====
    # filename_hint >= 0.5（文件名配对确认同一套卷）且仍有未匹配题时，允许按位置
    # 补配**未匹配**的题；不覆盖任何已有内容匹配结果（B 力度：提升优先级，不强制覆盖）。
    allow_positional = matched_count == 0 or (
        filename_hint >= 0.5 and matched_count < len(question_blocks))
    if allow_positional and len(question_blocks) > 0:
        # 从答案文本中提取所有A-D字母
        all_answers = re.findall(r'\b([A-Da-d])\b', answers_text)
        all_answers = [a.upper() for a in all_answers]

        # 如果答案数量与题目数量接近（误差 < 25%）
        if abs(len(all_answers) - len(question_blocks)) <= max(2, len(question_blocks) * 0.25):
            strategies.append('位置兜底匹配')
            for i, block in enumerate(question_blocks):
                # 判断题/无选项题禁止按位置灌字母（见 block_accepts_letter_answer）
                if not block.get('answer') and i < len(all_answers) \
                        and block_accepts_letter_answer(block):
                    block['answer'] = all_answers[i]
                    matched_count += 1
                    if block['question_number'] in no_answer_nums:
                        no_answer_nums.remove(block['question_number'])

    # 构建初步结果
    total = len(question_blocks)
    match_rate = matched_count / total if total > 0 else 0.0

    # ===== 策略7: LLM智能匹配兜底（仅当前6级匹配率<99%时触发） =====
    llm_used = False
    if match_rate < 0.99 and matched_count < total and answers_text.strip():
        logger.info(f"规则匹配率{round(match_rate*100,1)}%<99%，触发LLM智能匹配...")
        try:
            llm_map = llm_match_questions_answers(
                questions_text, answers_text, question_blocks, paper_name
            )
            if llm_map:
                strategies.append('LLM智能匹配兜底')
                llm_used = True
                for block in question_blocks:
                    q_num = block['question_number']
                    if not block.get('answer') and q_num in llm_map:
                        ans_entry = llm_map[q_num]
                        if ans_entry.get('answer') and all(c in "ABCD" for c in str(ans_entry.get("answer", ""))):
                            block['answer'] = ans_entry['answer']
                            matched_count += 1
                            if q_num in no_answer_nums:
                                no_answer_nums.remove(q_num)
                            if ans_entry.get('analysis'):
                                block['analysis'] = ans_entry['analysis']
                                analysis_count += 1
                match_rate = matched_count / total if total > 0 else 0.0
        except Exception as e:
            logger.warning(f"LLM匹配兜底失败: {e}")

    # ===== 静默错答检测（答案字段 vs 解析正文声明） =====
    # 字段完整率对"错答案"完全免疫：这里把矛盾显式化，写入 details 供上层上报。
    try:
        answer_conflicts = detect_answer_conflicts(question_blocks)
    except Exception as e:  # 校验绝不能阻断解析主流程
        logger.warning(f"答案一致性检测异常（已忽略）: {e}")
        answer_conflicts = []
    if answer_conflicts:
        logger.warning(
            f"检测到 {len(answer_conflicts)} 处答案与解析声明不一致（静默错答），"
            f"题号: {[c['question_number'] for c in answer_conflicts][:20]}"
        )

    return MatchResult(
        match_rate=match_rate,
        matched_count=matched_count,
        total_questions=total,
        questions=question_blocks,
        unmatched_question_numbers=no_answer_nums,
        extra_answer_numbers=list(extra_nums),
        analysis_count=analysis_count,
        strategy_used=' → '.join(strategies) if strategies else '无',
        details={
            'similarity': round(sim, 3),
            'answer_keys_total': len(answer_map),
            'answer_keys_used': len(answer_keys_used),
            'inline_from_question': len(inline_from_q) if inline_from_q else 0,
            'inline_from_answer': len(inline_from_a) if sim > 0.6 and inline_from_a else 0,
            'embedded_from_answer': len(embedded_map) if embedded_map else 0,
            'llm_fallback_used': llm_used,
            'answer_conflicts': answer_conflicts,
            'answer_conflict_count': len(answer_conflicts),
        }
    )


def _extract_embedded_answers(text: str) -> Dict[int, Dict[str, Optional[str]]]:
    """
    从答案文本中提取嵌入式答案（"故本题答案为D"等格式）。
    按题号定位，在每个题号块中搜索嵌入式答案标记。

    关键修正：如果答案出现在块的最开头（前200字符内且紧邻题号行），
    则很可能是上一题的答案，应跳过并继续向后搜索。

    返回: {题号: {'answer': 'A', 'analysis': '...'}}
    """
    if not text:
        return {}

    numbers = extract_question_numbers(text, exclude_paren_bracket=True, monotonic=True)
    if not numbers:
        # 无题号时：全局搜索嵌入式答案标记，按顺序分配
        all_embedded = []
        for fmt_name, pattern in EMBEDDED_ANSWER_PATTERNS:
            for m in pattern.finditer(text):
                ans = m.group(1).strip().upper()
                if ans in CN_ANSWER_MAP:
                    ans = CN_ANSWER_MAP[ans]
                if all(c in "ABCD" for c in str(ans)):
                    pos = m.start()
                    all_embedded.append({'answer': ans, 'position': pos})
        if all_embedded:
            # 按位置排序
            all_embedded.sort(key=lambda x: x['position'])
            result = {}
            for i, entry in enumerate(all_embedded):
                result[i + 1] = {'answer': entry['answer'], 'analysis': text[:500]}
            return result
        return {}

    lines = text.split('\n')
    result = {}

    for i, qn in enumerate(numbers):
        start_line = qn.line_index
        if i + 1 < len(numbers):
            end_line = numbers[i + 1].line_index
        else:
            end_line = len(lines)
        if end_line < start_line:
            end_line = start_line

        block_lines = lines[start_line:end_line]
        full_block = '\n'.join(block_lines)

        # 收集所有嵌入式答案匹配（含位置信息）
        all_matches = []
        for fmt_name, pattern in EMBEDDED_ANSWER_PATTERNS:
            for m in pattern.finditer(full_block):
                ans = m.group(1).strip().upper()
                if ans in CN_ANSWER_MAP:
                    ans = CN_ANSWER_MAP[ans]
                if all(c in "ABCD" for c in str(ans)):
                    all_matches.append({
                        'answer': ans,
                        'position': m.start(),
                        'format': fmt_name,
                    })

        if not all_matches:
            continue

        # 筛选：如果答案出现在块开头200字符内且紧邻题号开头（可能是上一题答案残留）
        # 则跳过该匹配，优先使用块中间或末尾的答案
        valid_matches = []
        for m in all_matches:
            pos = m['position']
            # 去掉块首题号行后的实际内容起始位置
            first_line = block_lines[0] if block_lines else ''
            # 计算题号行长度
            header_end = 0
            for line in block_lines[:1]:
                header_match = re.match(r'^(?:第\s*\d+\s*题|\d+\s*[.、．)）\]】])\s*', line)
                if header_match:
                    header_end = header_match.end()
            # 如果答案在块开头前200字符且紧随题号行之后
            if pos <= max(200, header_end + 100):
                # 可能是上一题残留，降优先级但保留作为备选
                m['_suspect_previous'] = True
            valid_matches.append(m)

        if not valid_matches:
            continue

        # 优先使用非疑似残留的匹配
        clean_matches = [m for m in valid_matches if not m.get('_suspect_previous')]
        best = (clean_matches or valid_matches)[-1]  # 取最后一个（最接近末尾）

        result[qn.number] = {
            'answer': best['answer'],
            'analysis': full_block,
        }

    return result


def _loose_answer_search(text: str, question_num: int) -> Optional[str]:
    """
    在答案文本中宽松搜索指定题号的答案。
    支持多种格式，包括嵌入式答案。
    """
    if not text:
        return None

    # 尝试找该题号对应的行
    lines = text.split('\n')
    for i, line in enumerate(lines):
        stripped = line.strip()

        # 检查是否以该题号开头
        # 支持: "1．" "1." "1、" "1)" "(1)" "1）" "１．" "【1】"
        num_patterns = [
            rf'^{question_num}\s*[.、．]\s*',
            rf'^{question_num}\s*[)）]\s*',
            rf'^[（(]\s*{question_num}\s*[）)]\s*',
            rf'^[\[【]\s*{question_num}\s*[\]】]\s*',
            rf'^第\s*{question_num}\s*题',
            # 全角数字
            rf'^[{_to_fullwidth(str(question_num))}]\s*[.、．]\s*',
        ]
        is_match = False
        for pat in num_patterns:
            if re.search(pat, stripped):
                is_match = True
                break

        if not is_match:
            continue

        # 找到该题号，从这一行开始扫描后续N行
        scan_lines = lines[i:min(i + 200, len(lines))]  # Fix 7: extended from 30 to 200
        scan_text = '\n'.join(scan_lines)

        # 先尝试嵌入式答案模式
        for fmt_name, pattern in EMBEDDED_ANSWER_PATTERNS:
            m = pattern.search(scan_text)
            if m:
                ans = m.group(1).strip().upper()
                if ans in CN_ANSWER_MAP:
                    ans = CN_ANSWER_MAP[ans]
                if all(c in "ABCD" for c in str(ans)):
                    return ans

        # 再尝试标准答案模式
        ans_patterns = [
            re.compile(r'[【《<\[]?\s*答\s*案\s*[】》>\]：:：]\s*([A-Da-d])'),
            re.compile(r'(?:参考)?答案\s*[：:：]\s*([A-Da-d])'),
            re.compile(r'正确(?:答案|选项)[：:：]?\s*([A-Da-d])'),
        ]
        for pat in ans_patterns:
            m = pat.search(scan_text)
            if m:
                ans = m.group(1).strip().upper()
                if all(c in "ABCD" for c in str(ans)):
                    return ans

        # 如果该行就是纯答案（如 "1. D"）
        direct = re.search(rf'^{question_num}\s*[.、．)）]\s*([A-Da-d])\s*$', stripped)
        if direct:
            return direct.group(1).upper()

    # 全局宽松搜索
    return _global_loose_answer_search(text, question_num)


def _global_loose_answer_search(text: str, question_num: int) -> Optional[str]:
    """最后的全局宽松搜索，不依赖题号定位"""
    # 搜索 "N. X" 模式（X为A-D）
    # 注意：只在较短的匹配中查找，避免匹配到选项内容
    pattern = re.compile(
        rf'(?:^|\n)\s*{question_num}\s*[.、．)）]\s*([A-Da-d])\s*(?:\s|$)',
        re.MULTILINE
    )
    m = pattern.search(text)
    if m:
        return m.group(1).upper()

    # 最后尝试：在文本中找第N个嵌入式答案模式
    all_embedded = []
    for fmt_name, pat in EMBEDDED_ANSWER_PATTERNS:
        for match in pat.finditer(text):
            all_embedded.append({
                'answer': match.group(1).upper(),
                'position': match.start()
            })
    if all_embedded and question_num <= len(all_embedded):
        # 按位置排序后取第question_num个
        all_embedded.sort(key=lambda x: x['position'])
        idx = question_num - 1
        if idx < len(all_embedded):
            ans = all_embedded[idx]['answer']
            if all(c in "ABCD" for c in str(ans)):
                return ans

    return None


def _to_fullwidth(text: str) -> str:
    """将半角数字字符串转为全角数字字符串"""
    result = []
    for c in text:
        code = ord(c)
        if ord('0') <= code <= ord('9'):
            result.append(chr(code + 0xFEE0))
        else:
            result.append(c)
    return ''.join(result)


def _extract_inline_answers(text: str, exclude_paren_bracket: bool = False) -> Dict[int, Dict[str, Optional[str]]]:
    """从完整文本中按题号提取内联答案。

    exclude_paren_bracket=True 用于答案解析文本（解析正文"（1）（2）"子项序号
    会被 paren 模式误判为题号，需排除）。
    """
    numbers = extract_question_numbers(text, exclude_paren_bracket=exclude_paren_bracket,
                                       monotonic=exclude_paren_bracket)
    if not numbers:
        return {}

    lines = text.split('\n')
    result = {}

    for i, qn in enumerate(numbers):
        start_line = qn.line_index
        if i + 1 < len(numbers):
            end_line = numbers[i + 1].line_index
        else:
            end_line = len(lines)

        block_lines = lines[start_line:end_line]
        extracted = extract_answer_from_lines(block_lines)
        if extracted and extracted.get('answer') and all(c in 'ABCD' for c in (extracted.get('answer') or '')):
            result[qn.number] = {
                'answer': extracted['answer'],
                'analysis': extracted.get('analysis'),
            }

    return result


# ============ 科目检测 ============

class SubjectDetection(tuple):
    """detect_subject_category() 的返回值。

    形态是 2 元组 (subject_name, confidence)，使既有调用方
    `name, confidence = detect_subject_category(text)` 完全不受影响；
    同时把「命中关键词」挂在属性上，供前端展示建议依据。

    - subject_name: 命中的科目名（与 question_subject.subject_name 一致）；
      全 0 分（一个关键词都没命中）时为空字符串，表示「无可信建议」。
     - confidence: 命中关键词加权和 / 理论最大加权和，取值 [0, 1]。
    """

    # 命中关键词列表（供前端展示「建议依据」）；不占 tuple 槽位，
    # 以保证 `name, confidence = detect_subject_category(text)` 解包不变。
    matched_keywords: List[str]

    def __new__(cls, subject_name: str, confidence: float,
                matched_keywords: Optional[List[str]] = None) -> 'SubjectDetection':
        obj = super().__new__(cls, (subject_name, confidence))
        obj.matched_keywords = list(matched_keywords or [])
        return obj


    @property
    def subject_name(self) -> str:
        return self[0]

    @property
    def confidence(self) -> float:
        return self[1]

    def __repr__(self) -> str:  # 便于日志与调试
        return (f'SubjectDetection(subject_name={self[0]!r}, confidence={self[1]!r}, '
                f'matched_keywords={self.matched_keywords!r})')


# 进程内缓存：科目名 → 关键词分组。DB 为权威来源，失败时降级为字典键名。
_subject_keywords_cache: Optional[Dict[str, Dict[str, List[str]]]] = None


def load_subject_keywords() -> Dict[str, Dict[str, List[str]]]:
    """
    加载「科目名 → 关键词分组」映射（单一事实来源的读出口）。

    - 科目名来自 question_subject 表（不再硬编码 3 个字符串）；
    - 关键词分组来自 SUBJECT_KEYWORDS 这份唯一字典；
    - DB 不可用/表为空时降级为字典自身的键名，保证纯文本场景仍可工作；
    - 进程内缓存，避免每次分类都查库。
    """
    global _subject_keywords_cache
    if _subject_keywords_cache is not None:
        return _subject_keywords_cache

    names: List[str] = []
    try:
        from ..models.models import QuestionSubject
        from ..core.database import SessionLocal
        db = SessionLocal()
        try:
            rows = db.query(QuestionSubject).order_by(
                QuestionSubject.sort_order, QuestionSubject.subject_id
            ).all()
        finally:
            db.close()
        for row in rows:
            name = getattr(row, 'subject_name', None)
            status = getattr(row, 'status', None)
            if not name:
                continue
            if status is not None and int(status) != 1:
                continue  # 停用科目不参与识别
            names.append(str(name))
    except Exception as e:  # 查库失败不应阻断识别
        logger.warning(f'读取 question_subject 失败，降级为内置科目名: {e}')

    result: Dict[str, Dict[str, List[str]]] = {}
    for name in (names or list(SUBJECT_KEYWORDS.keys())):
        groups = SUBJECT_KEYWORDS.get(name)
        if groups is None:
            # DB 新增科目但暂无关键词分组：登记为「无词组」，不参与命中
            logger.warning(f'科目 {name!r} 没有关键词分组（SUBJECT_KEYWORDS 未覆盖），不参与自动识别')
            groups = {}
        result[name] = groups

    _subject_keywords_cache = result
    return result


def reset_subject_keywords_cache() -> None:
    """清空科目关键词缓存（DB 科目变更后调用，测试用）。"""
    global _subject_keywords_cache
    _subject_keywords_cache = None


def detect_subject_category(text: str) -> SubjectDetection:
    """
    从文本内容自动检测科目大类。

    返回 (subject_name, confidence)，并可通过 `.matched_keywords` 取命中关键词。

    置信度 = 命中关键词加权和 / 理论最大加权和
      分子：Σ 命中关键词出现次数 × 档位权重（core=5, high=3, normal=1）
      分母：全科目命中关键词出现次数合计 × 最高档权重
          —— 即「本文本理论上能达到的最大加权和」。所有科目共用同一个分母，
          因此赢家选择与老的按原始加权分排序**完全一致**，只有置信度语义被修正。
      区间 [0, 1]，且与文本长度基本无关（采样固定 3000 字）。

    低置信度不再静默回退「行测」：
      - 命中为空（全 0 分）→ 返回 ('', 0.0)，由调用方决定回退手选 + 标 need_review；
      - 有命中但 confidence < SUBJECT_CONFIDENCE_THRESHOLD → 仍返回最匹配科目名，
        由调用方自行标记 need_review。
    """
    if not text:
        return SubjectDetection('', 0.0, [])

    keywords_by_subject = load_subject_keywords()
    if not keywords_by_subject:
        return SubjectDetection('', 0.0, [])

    text_sample = text[:3000].lower()  # 扩大采样范围，转小写匹配

    matched_by_subject: Dict[str, List[str]] = {}
    weighted_by_subject: Dict[str, int] = {}
    counted_keywords = set()  # 同一关键词出现在多个科目字典时，总次数只计一次
    total_occurrences = 0

    for subject, kw_groups in keywords_by_subject.items():
        matched: List[str] = []
        weighted_sum = 0
        for tier, keywords in kw_groups.items():
            weight = SUBJECT_KEYWORD_WEIGHTS.get(tier, 1)
            for kw in keywords:
                if kw in matched:
                    continue  # 同一关键词跨档位重复登记只计一次（取最高档）
                count = text_sample.count(kw.lower())
                if count <= 0:
                    continue
                matched.append(kw)
                weighted_sum += count * weight
                kw_lower = kw.lower()
                if kw_lower not in counted_keywords:
                    counted_keywords.add(kw_lower)
                    total_occurrences += count
        if matched:
            matched_by_subject[subject] = matched
            weighted_by_subject[subject] = weighted_sum

    if not matched_by_subject or total_occurrences <= 0:
        # 全 0 分：无任何关键词命中，不静默错分
        return SubjectDetection('', 0.0, [])

    # 理论最大加权和：假设全部命中词都属于该科目且都是最高档(core)权重
    theoretical_max = SUBJECT_MAX_KEYWORD_WEIGHT * total_occurrences
    best = max(weighted_by_subject, key=lambda s: weighted_by_subject[s])
    confidence = min(weighted_by_subject[best] / theoretical_max, 1.0)

    return SubjectDetection(best, round(confidence, 2), matched_by_subject[best])


# ============ 答案解析提取 ============

# 解析格式模式（支持多种常见格式）
ANALYSIS_PATTERNS = [
    # 标准格式：解析：xxx / 答案解析：xxx / 详细解析：xxx
    r'解析[：:]\s*(.+?)(?=\n\n|\n\d+[\.、]|\n[第一二三四五六七八九十]|\Z)',
    r'答案解析[：:]\s*(.+?)(?=\n\n|\n\d+[\.、]|\n[第一二三四五六七八九十]|\Z)',
    r'详细解析[：:]\s*(.+?)(?=\n\n|\n\d+[\.、]|\n[第一二三四五六七八九十]|\Z)',
    # 方括号格式：【解析】xxx / 【答案解析】xxx / 【详解】xxx
    r'【解析】\s*(.+?)(?=\n\n|\n\d+[\.、]|\n[第一二三四五六七八九十]|\Z)',
    r'【答案解析】\s*(.+?)(?=\n\n|\n\d+[\.、]|\n[第一二三四五六七八九十]|\Z)',
    r'【详解】\s*(.+?)(?=\n\n|\n\d+[\.、]|\n[第一二三四五六七八九十]|\Z)',
    # 括号格式：(解析)xxx
    r'\(解析\)\s*(.+?)(?=\n\n|\n\d+[\.、]|\n[第一二三四五六七八九十]|\Z)',
    # 换行格式
    r'解析[:：]\s*\n(.+?)(?=\n\n|\n\d+[\.、]|\n[第一二三四五六七八九十]|\Z)',
]

def extract_analysis(text: str) -> str:
    """
    从文本中提取答案解析，支持多种格式
    返回提取的解析文本，未找到返回空字符串
    """
    if not text:
        return ''
    
    for pattern in ANALYSIS_PATTERNS:
        match = re.search(pattern, text, re.DOTALL | re.IGNORECASE)
        if match:
            analysis = match.group(1).strip()
            # 清洗多余空白
            analysis = re.sub(r'\s+', ' ', analysis)
            if len(analysis) > 10:  # 过滤太短的误匹配
                return analysis
    
    # 位置兜底：答案后、下一题目前的文本
    answer_pos = max(
        text.rfind('答案'),
        text.rfind('answer'),
        text.rfind('正确答案'),
    )
    if answer_pos > 0:
        remaining = text[answer_pos:answer_pos+500]
        # 取第一段非空文本
        for para in remaining.split('\n\n'):
            para = para.strip()
            if len(para) > 10 and not re.match(r'^[\d一二三四五六七八九十][\.、]', para):
                return para
    
    return ''


# ============ AnswerValidator: 数据完整性校验 ============

class AnswerValidator:
    """
    Pipeline第6阶段 — 对匹配后的题目进行系统性校验。
    校验答案合法性、字段完整性、图片关联、题号连续性，并计算置信度。
    """

    @staticmethod
    def validate(questions: List[Dict[str, Any]], strategy_used: str = '') -> List[Dict[str, Any]]:
        """
        对每道题执行校验，填充 confidence 和 validation_errors 字段。

        校验规则：
        1. 答案-选项一致性：答案字母必须在options中存在
        2. 多选题答案拆分校验
        3. 必填字段检查
        4. 题型-选项一致性
        5. 置信度评分
        """
        for q in questions:
            errors = []
            options = q.get('options', [])
            answer = q.get('answer', '') or ''
            qtype = q.get('question_type', '单选题')
            content = q.get('content', '') or q.get('question_content', '')

            # ★ 申论题豁免选择题校验。
            #   下面 1-4 条规则全部是为「有选项、答案是字母」的选择题设计的：
            #     · 第3条 `len(options) < 2 → 选项不足` 对申论**必然**成立
            #       （申论是主观题，本来就没有选项）→ 每题都进validation_errors
            #       → 前端弹「校验异常题目: 第1,2,3,4题」
            #     · 第1条答案字母校验对长文本答案同样会误报
            #     · _compute_confidence 也是按选项匹配度打分 → confidence 0.0
            #       → 前端弹「低置信度题目(建议人工核对): 第1,2,3,4题」
            #   申论的正确性判据是**题号+分值+题干指纹**三方交叉校验
            #   （见 question_import._essay_cross_validate），不是选项匹配。
            #   故此处直接给高分放行，把正确性判定交给申论专用校验器。
            if q.get('format') == 'essay':
                if not content or len(str(content).strip()) < 4:
                    errors.append('题目内容为空或过短')
                q['confidence'] = 0.95
                q['validation_errors'] = errors
                continue

            # 1. 答案-选项一致性
            option_keys = {o.get('key', '') for o in options if isinstance(o, dict)}
            if answer and answer != '待补充':
                answer_letters = list(answer.upper())
                for letter in answer_letters:
                    if letter in 'ABCD' and letter not in option_keys:
                        if option_keys:  # 有选项但答案不在选项中
                            errors.append(f'答案"{letter}"不在选项{option_keys}中')
                            break

            # 2. 多选题答案拆分校验
            if qtype == '多选题' and len(answer) > 1:
                if not all(c in 'ABCD' for c in answer.upper()):
                    errors.append(f'多选题答案"{answer}"包含非法字符')

            # 3. 必填字段检查
            if not content or len(str(content).strip()) < 4:
                errors.append('题目内容为空或过短')
            if len(options) < 2:
                errors.append(f'选项不足(仅{len(options)}个)')

            # 4. 题型-选项一致性(判断题)
            if len(options) == 2 and qtype == '单选题':
                if answer and answer.upper() not in ('A', 'B'):
                    errors.append('判断题答案必须为A或B')

            # 5. 置信度评分
            confidence = AnswerValidator._compute_confidence(
                answer, q, strategy_used, errors
            )

            q['confidence'] = round(confidence, 2)
            q['validation_errors'] = errors

        # 题号连续性检测
        # ★ 题号可能是 str（申论解析器统一产出 str），必须先转 int 再比较，
        #   否则 min()/max() 在混合类型上抛 TypeError: '<' not supported between str and int
        numbers = []
        for q in questions:
            raw_no = q.get('question_number')
            if raw_no in (None, ''):
                continue
            try:
                numbers.append(int(raw_no))
            except (TypeError, ValueError):
                continue
        if numbers:
            expected = set(range(min(numbers), max(numbers) + 1))
            missing = sorted(expected - set(numbers))
            if missing:
                logger.warning(f"[Validator] 题号不连续，缺失: {missing[:20]}")

        return questions

    @staticmethod
    def _compute_confidence(answer: str, question: dict, strategy: str, errors: list) -> float:
        """计算匹配置信度"""
        score = 0.60  # 默认基准

        # 答案来源评分
        if strategy:
            if '题号分段解析' in strategy:
                score = 0.95
            elif '嵌入式答案提取' in strategy:
                score = 0.85
            elif '连续答案序列' in strategy or '纯序列' in strategy:
                score = 0.75
            elif '增强纯序列' in strategy:
                score = 0.65
            elif '位置兜底' in strategy:
                score = 0.50
            elif 'LLM' in strategy:
                score = 0.40

        # 完整性加分
        analysis = question.get('analysis', '') or ''
        if analysis and len(str(analysis)) > 10:
            score += 0.05

        # 无答案扣分
        if not answer or answer == '待补充':
            score -= 0.20

        # 有校验错误扣分
        if errors:
            score -= 0.10 * len(errors)

        return max(0.0, min(1.0, score))


# ============ NumberFormatNormalizer: 跨格式题号统一 ============

class NumberFormatNormalizer:
    """
    统一不同文档来源的题号表示差异。
    处理全角数字、中文数字、不同分隔符等格式差异。
    """

    # 全角数字→半角映射
    FULLWIDTH_DIGITS = str.maketrans('０１２３４５６７８９', '0123456789')

    # 中文数字(1-99常用)
    CN_NUMBERS = {
        '一': 1, '二': 2, '三': 3, '四': 4, '五': 5,
        '六': 6, '七': 7, '八': 8, '九': 9, '十': 10,
        '十一': 11, '十二': 12, '十三': 13, '十四': 14, '十五': 15,
        '十六': 16, '十七': 17, '十八': 18, '十九': 19, '二十': 20,
    }

    @classmethod
    def normalize_text(cls, text: str) -> str:
        """
        预处理文本：统一所有题号格式为 "N." 格式。
        - 全角数字→半角
        - 中文数字→阿拉伯（仅行首题号位置）
        - 统一分隔符
        """
        if not text:
            return text

        # 全角数字→半角
        text = text.translate(cls.FULLWIDTH_DIGITS)

        # 行首中文数字→阿拉伯（仅题号位置）
        lines = text.split('\n')
        for i, line in enumerate(lines):
            stripped = line.strip()
            for cn, num in cls.CN_NUMBERS.items():
                # 匹配 "一、" "一." "一．" "一)" 等格式
                if stripped.startswith(cn) and len(stripped) > 1:
                    if stripped[len(cn)] in '.、．)）':
                        lines[i] = line.replace(cn, str(num), 1)
                        break

        return '\n'.join(lines)

    @classmethod
    def extract_number(cls, text: str) -> Optional[int]:
        """从文本行提取标准化的题号"""
        if not text:
            return None
        text = text.strip().translate(cls.FULLWIDTH_DIGITS)
        for cn, num in cls.CN_NUMBERS.items():
            if text.startswith(cn):
                return num
        # 标准数字提取
        m = re.match(r'(\d+)', text)
        return int(m.group(1)) if m else None


# ============================================================================
# 行测解析（分节路由 / 分离配对）已搬迁至 text_parser_xingce.py（任务 44，纯移动）
# ============================================================================
#
# 三个入口函数 route_xingce_sections / split_xingce_answer_blocks /
# xingce_cross_validate 及其配套常量与私有函数，从本文件 4460-4887 行
# **逐字节搬迁**到 ``text_parser_xingce.py``，函数体与搬迁前完全一致。
#
# 本文件只做 re-export，因此所有
#     from app.services.text_parser import route_xingce_sections
# 形式的调用方**零改动**。
#
# 为何不用 text_parser/ 目录而用扁平模块：目录形态的 text_parser/（含
# __init__.py）在 import 时会遮蔽同名的 text_parser.py，导致
# from app.services.text_parser import X 解析到包、模块级属性全部丢失；
# 不含 __init__.py 的目录又会让 text_parser 不成为 package、子模块无法导入。
# L0 红线按**文件路径**读取 text_parser.py，故它必须保持为可导入的模块，
# text_parser/xingce.py 这一路径不可行，采用等价的扁平模块。
#
# 申论解析（_parse_essay_document 及其 15 个符号）与 extract_question_blocks
# 按 L0 红线要求留在本文件原地未动 —— 后者被前者入口直接调用，且其函数体
# 哈希是 L0 断言的基线。
#
# 本 import 必须放在本文件**末尾**：text_parser_xingce.py 末尾要解析
# text_parser.extract_question_blocks，届时本模块已执行到此处、该函数已定义
# （Python 3.13.5 上已对三种 import 顺序实测通过）。
from app.services.text_parser_xingce import (  # noqa: E402  (文件末尾 re-export)
    XINGCE_ANSWER_ANCHOR_PATTERN,
    XINGCE_MATERIAL_PATTERN,
    XINGCE_MIN_SECTION_HITS,
    XINGCE_QNUM_PATTERN,
    XINGCE_SECTION_NAMES,
    XINGCE_SECTION_PATTERN,
    _xingce_anchor_nums,
    _xingce_clean_qnums,
    _xingce_section_intervals,
    _XINGCE_SEC_ALT,
    route_xingce_sections,
    split_xingce_answer_blocks,
    xingce_cross_validate,
)


# ======================================================================
# 答案文档专项解析（2026-10-25）
#
# 事故：教师上传「题本.pdf + 答案解析.pdf」后，两个文件各自按
# `extract_question_blocks()` 切块。题本 125 块、答案卷只有 95 块，
# 前端因此显示「题目 125 / 答案 95」，教师判定为"答案对不上"。
# 实测答案卷按题号锚点解析（parse_answer_text_to_map）恰好 125 条。
#
# 结论：答案卷不是"题目文档"，不能复用题干切块器。这里提供
#   ① looks_like_answer_document  —— 判定文件角色
#   ② extract_answer_entries       —— 答案卷 → 题号/答案/解析条目
# 供导入预览使用，保证两侧计数同口径（题号集合可比对）。
# ======================================================================

_ANSWER_DOC_NAME_RE = re.compile(r'(答案|解析|参考答案|answer|key)', re.IGNORECASE)
_ANSWER_LINE_RE = re.compile(
    r'(?m)^\s*(\d{1,3})\s*[.．、]?\s*(?:[A-DＡ-Ｄ]{1,4}|正确|错误|对|错)\s*$')
_ANSWER_MARKER_RE = re.compile(r'正确答案|参考答案|【答案】|答案[:：]')
_OPTION_LINE_RE = re.compile(r'(?m)^\s*[A-DＡ-Ｄ]\s*[.．、]')


def looks_like_answer_document(text: str, filename: str = '') -> bool:
    """判断上传文件是否为「答案/解析」文档。

    只做角色判定，不解析内容。文件名命中即认为答案卷（教师命名惯例最可靠）；
    否则看正文信号：答案短行远多于选项行，或大量"正确答案/参考答案"标记。
    """
    if filename and _ANSWER_DOC_NAME_RE.search(filename):
        return True
    if not text:
        return False
    head = text[:20000]
    answer_lines = len(_ANSWER_LINE_RE.findall(head))
    markers = len(_ANSWER_MARKER_RE.findall(head))
    option_lines = len(_OPTION_LINE_RE.findall(head))
    if markers >= 10 and answer_lines >= 5:
        return True
    return answer_lines >= 5 and option_lines < answer_lines


def extract_answer_entries(text: str) -> list:
    """把答案/解析文档解析成条目列表（按题号升序）。

    与 `smart_match_questions_answers` 使用同一组答案映射来源
    （题号锚点 → 嵌入式答案 → 连续序列），因此两侧题号集合可比对。
    返回：[{'number': int, 'answer': str, 'analysis': str}]
    """
    if not text or not text.strip():
        return []

    answer_map: Dict[int, Dict[str, Optional[str]]] = {}
    for num, data in (parse_answer_text_to_map(text) or {}).items():
        _merge_answer_entry(answer_map, num, data)
    try:
        embedded = _extract_embedded_answers(text) or {}
    except Exception:  # noqa: BLE001 — 兜底策略失败不能拖垮整份文档
        embedded = {}
    for num, data in embedded.items():
        _merge_answer_entry(answer_map, num, data)
    try:
        seq = parse_answer_sequence(text) or {}
    except Exception:  # noqa: BLE001
        seq = {}
    for num, data in seq.items():
        _merge_answer_entry(answer_map, num, data)

    entries = []
    for num in sorted(answer_map.keys(), key=lambda x: int(x)):
        data = answer_map[num] or {}
        answer = str(data.get('answer') or '').strip()
        analysis = str(data.get('analysis') or '').strip()
        # 解析缺失时按题号回取原文段落（首题的解析常被标题行/页眉截断）
        if not analysis:
            analysis = _strip_answer_header(answer_region_for(text, num), int(num))
        else:
            analysis = _strip_answer_header(analysis, int(num))
        entries.append({
            'number': int(num),
            'answer': answer,
            'analysis': analysis,
        })
    return entries


def _strip_answer_header(region: str, number: int) -> str:
    """去掉答案段落开头的「题号 + 答案字母」行与空行，只留解析正文。"""
    if not region:
        return ''
    lines = [ln for ln in str(region).split('\n')]
    header = re.compile(r'^\s*%d\s*[.．、]?\s*(?:[A-DＡ-Ｄ]{1,4})?\s*$' % int(number))
    while lines and (not lines[0].strip() or header.match(lines[0])):
        lines.pop(0)
    return '\n'.join(lines).strip()


# ======================================================================
# 行测资料分析「材料–小题」绑定（2026-10-25）
#
# 实测：解析器只在每组材料的第一题挂 material_text，235 道入库行测题
# 因此全部 group_id=0 —— 前端每题单看，材料与小题断裂。
#
# 组边界在原文里是稳定的：`（一）（二）（三）…` 独占一行
# （22/22 套 2024 真题命中，每组 1~6 个标记，资料分析每组 5 题）。
# 按标记切段 → 段内重新切题 → 把段首材料挂到该段全部小题。
# 申论走自己的文档级材料链路，这里直接跳过，避免双重挂载。
# ======================================================================

# 材料标记行：允许行尾跟纯图片材料（实测 2025 安徽行测“（三） [IMAGE:x_0] [IMAGE:x_1]”）。
# 用零宽前瞻而非吞掉图片 token：m.end() 停在图片前，后续 chunk 仍能把图片收进材料。
_XINGCE_SET_MARKER = re.compile(
    r'(?m)^[ \t]*（[一二三四五六七八九十]{1,3}）[ \t]*'
    r'(?=(?:\[IMAGE:[^\]]+\][ \t]*)*$)'
)
_SET_IMAGE_RE = re.compile(r'\[IMAGE:[^\]]+\]')
# 题号行必须排除「小数+单位」：`40.2%。` 会被朴素正则认成第 40 题（实测甘肃教材）。
_QNUM_LINE_START = re.compile(r'(?m)^[ \t]*(\d{1,3})[ \t]*[.．、](?!\d)')
_SECTION_HEAD_LINE = re.compile(r'^[ \t]*第[一二三四五六七八九十]+部分.*$')
_MIN_MATERIAL_CHARS = 30

# OCR 归一化：MinerU Markdown 用 ASCII (一)(二)，并把题号粘在上一行末尾。
# 只在 OCR 出口调用，避免影响文本型 PDF 的既有切分（2026-10-31 P4）。
_ASCII_SET_MARKER = re.compile(r'(?m)^[ \t]*\(([一二三四五六七八九十]{1,3})\)[ \t]*$')
_OCR_GLUED_QNUM = re.compile(
    r'(?<=[\u4e00-\u9fff。！？；：”"）\)])[ \t]*(\d{2,3})[ \t]*[.．、][ \t]*'
    r'(?=(?:[\u4e00-\u9fff“（(])|(?:19|20)\d{2}[ \t]*年)'
)
# OCR 会把题号直接粘在年份前（106.2021年）；补一个空格，
# 否则 _QNUM_LINE_START 的 (?!\d) 会把它当小数，材料段边界整体错位。
_OCR_QNUM_YEAR_GAP = re.compile(r'(?m)^[ \t]*(\d{2,3})[.．、](?=(?:19|20)\d{2}[ \t]*年)')


def normalize_ocr_markdown(text: str) -> str:
    """把 MinerU OCR 文本归一化到与文本层 PDF 同构的切分前提。

    只做两件低风险替换：
    1. 行首 ASCII (一) 改为全角（一），让资料分析材料标记能被识别；
    2. 把粘在上一行末尾的 2~3 位题号断到新行，如
       ...高1.79个百分点108.2023年... → ...高1.79个百分点（换行）108.2023年...。

    断行只认「题号 + 点/顿号 + 中文或年份」的强信号，且题号至少两位，
    因此 1.79、93.37、58.05% 这类小数不会被误切。
    """
    if not text:
        return text
    normalized = _ASCII_SET_MARKER.sub(lambda m: f'（{m.group(1)}）', text)
    normalized = _OCR_QNUM_YEAR_GAP.sub(lambda m: m.group(1) + '. ', normalized)
    return _OCR_GLUED_QNUM.sub(lambda m: '\n' + m.group(1) + '. ', normalized)


def _clean_material_header(header: str) -> str:
    """去掉材料头里的分段标题与材料序号行，保证同组各题指纹一致。

    实测：组内第一题的材料头会带上「第五部分 资料分析」「（一）」，
    而后续题不带 → 按内容哈希分组时会被拆成多组，材料又变成只见一题。
    """
    lines = []
    for ln in str(header or '').split('\n'):
        if _XINGCE_SET_MARKER.match(ln):
            # 纯图片材料（“（三） [IMAGE:…]”）去掉序号行时必须留下占位符，
            # 否则整行被清洗掉，题组最终拿不到任何材料（2026-10-28 实测）。
            images = _SET_IMAGE_RE.findall(ln)
            if images:
                lines.append(' '.join(images))
            continue
        if _SECTION_HEAD_LINE.match(ln):
            continue
        lines.append(ln)
    return '\n'.join(lines).strip()


def extract_question_blocks_with_material_sets(text: str) -> list:
    """行测：按 `（一）（二）…` 材料标记切段，把材料绑定到段内所有小题。

    实现要点：**不重新切题**（重切会多出 2~3 个幻影题块），而是在
    原题块基础上按题号区间回填 material_text，题块数量与题号完全不变。

    - 无标记 / 申论文档 → 原样返回（零回归）
    - 段区间 = [段内首个题号, 下一段首个题号 - 1]，最后一段到最后
    """
    blocks = extract_question_blocks(text)
    if not blocks:
        return blocks
    if any((b.get('format') == 'essay') for b in blocks):
        return blocks

    marks = list(_XINGCE_SET_MARKER.finditer(text))
    if not marks:
        return blocks

    # 只在「资料分析」分段内绑定材料：`（一）（二）` 在言语/判断等分段里
    # 也会出现（实测国考 4 个标记里只有资料分析内的属于材料组），
    # 不加分段约束会把 68 道无关题挂到同一份材料上。
    sec_start, sec_end = 0, len(text)
    try:
        routing = route_xingce_sections(text) or {}
        for sec in routing.get('sections') or []:
            if '资料分析' in str(sec.get('name') or ''):
                sec_start, sec_end = int(sec['start']), int(sec['end'])
                break
    except Exception:  # noqa: BLE001 — 分段失败就退回全文，不阻断导入
        pass

    marks = [m for m in marks if sec_start <= m.start() < sec_end]
    if not marks:
        return blocks

    # 每段：标记位置 → (段首材料, 该段首个题号)
    segments = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else sec_end
        chunk = text[m.end():end]
        qm = _QNUM_LINE_START.search(chunk)
        if not qm:
            continue
        first_num = int(qm.group(1))
        header = _XINGCE_SET_MARKER.sub('', chunk[:qm.start()], count=1)
        header = _clean_material_header(header)
        segments.append((first_num, header))

    if not segments:
        return blocks

    for idx, (first_num, header) in enumerate(segments):
        last_num = segments[idx + 1][0] - 1 if idx + 1 < len(segments) else 10 ** 6
        # 纯图片材料（如 2021 北京乡镇卷“（一） [IMAGE:…]”）清洗后只剩
        # 20~30 字符的占位符，旧规则会按“材料过短”整组跳过，导致
        # q111–115 / q116–120 两道资料分析组完全没有材料。有图片 token 时
        # 长度不再是拒绝条件，题数区间检查仍保留，避免把图片误当组边界。
        has_set_image = bool(_SET_IMAGE_RE.search(header))
        if len(header) < _MIN_MATERIAL_CHARS and not has_set_image:
            continue
        # 资料分析每组 4~5 题（实测 22 套）。若区间内题数超出 [2,6]，说明
        # 漏检了组边界（如江苏/辽宁），此时**宁可不挂**也不把 10~19 道题
        # 挂到同一份材料上 —— 错挂比缺材料更难被教师发现。
        in_range = [b for b in blocks
                    if b.get('question_number') is not None
                    and first_num <= int(b['question_number']) <= last_num]
        if not (2 <= len(in_range) <= 6):
            continue
        for block in in_range:
            # 覆盖题块自带的 material_text：它常带「第五部分/（一）」前缀，
            # 与同组后续题不一致，会导致按内容哈希分组时被拆成多组。
            block['material_text'] = header
    return blocks
