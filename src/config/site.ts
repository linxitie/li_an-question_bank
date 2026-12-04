/**
 * 站点法务与联系方式配置。
 *
 * TODO_ 前缀表示「运营主体尚未提供」，页面统一显示「信息补充中」，
 * 绝不把示例 ICP / 电话当正式信息发布。
 */
export const SITE_LEGAL = {
  companyName: 'TODO_运营主体全称',
  address: 'TODO_注册地址',
  icp: 'TODO_ICP备案号',
  email: 'TODO_客服邮箱',
  phone: 'TODO_客服电话',
  workHours: 'TODO_工作时间',
  version: 'v1.0',
  updatedAt: '2026-12-04',
  effectiveAt: '2026-12-04'
} as const;

export function legalValue(value: string): string {
  return value.startsWith('TODO_') ? '信息补充中' : value;
}
