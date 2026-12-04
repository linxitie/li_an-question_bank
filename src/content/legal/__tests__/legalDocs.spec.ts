import { describe, expect, it } from 'vitest';
import { LEGAL_DOCS, LEGAL_DOC_MAP, getLegalDoc } from '../index';
import { legalValue } from '@/config/site';

describe('法务文档注册表', () => {
  it('包含四份公开文档且 id 唯一', () => {
    expect(LEGAL_DOCS.map((d) => d.id)).toEqual([
      'user-agreement',
      'privacy',
      'notice',
      'contact'
    ]);
    expect(new Set(LEGAL_DOCS.map((d) => d.id)).size).toBe(4);
  });

  it('每份文档都有版本、日期、摘要与章节', () => {
    for (const doc of LEGAL_DOCS) {
      expect(doc.title.length).toBeGreaterThan(0);
      expect(doc.version).toMatch(/^v?\d/);
      expect(doc.updatedAt).toMatch(/^\d{4}-\d{2}-\d{2}$/);
      expect(doc.effectiveAt).toMatch(/^\d{4}-\d{2}-\d{2}$/);
      expect(doc.summary.length).toBeGreaterThan(10);
      expect(doc.sections.length).toBeGreaterThanOrEqual(8);
      for (const section of doc.sections) {
        expect(section.id.length).toBeGreaterThan(0);
        expect(section.title.length).toBeGreaterThan(0);
        const hasBody =
          (section.paragraphs && section.paragraphs.length > 0) ||
          (section.bullets && section.bullets.length > 0) ||
          (section.ordered && section.ordered.length > 0) ||
          Boolean(section.table) ||
          Boolean(section.note);
        expect(hasBody).toBe(true);
      }
    }
  });

  it('用户协议 14 节、隐私政策 10 节 + 3 附件、法律声明 8 节、联系我们 8 节', () => {
    expect(LEGAL_DOC_MAP['user-agreement'].sections).toHaveLength(14);
    expect(LEGAL_DOC_MAP.privacy.sections).toHaveLength(13);
    expect(LEGAL_DOC_MAP.notice.sections).toHaveLength(8);
    expect(LEGAL_DOC_MAP.contact.sections).toHaveLength(8);
  });

  it('按 id 取文档，未知 id 返回 undefined', () => {
    expect(getLegalDoc('privacy')?.title).toContain('隐私');
    expect(getLegalDoc('join-us')).toBeUndefined();
  });

  it('TODO_ 占位值统一显示为信息补充中', () => {
    expect(legalValue('TODO_公司全称')).toBe('信息补充中');
    expect(legalValue('北京示例科技有限公司')).toBe('北京示例科技有限公司');
  });
});
