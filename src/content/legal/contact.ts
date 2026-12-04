import type { LegalDoc } from './types';
import { SITE_LEGAL, legalValue } from '@/config/site';

export const contact: LegalDoc = {
  id: 'contact',
  title: '联系我们',
  navTitle: '联系我们',
  version: SITE_LEGAL.version,
  updatedAt: SITE_LEGAL.updatedAt,
  effectiveAt: SITE_LEGAL.effectiveAt,
  summary:
    '遇到账号、内容、数据权利、侵权投诉或合作问题，可以通过站内反馈、客服邮箱或电话联系我们。',
  sections: [
    {
      id: 'operator',
      title: '一、运营主体',
      table: {
        head: ['项目', '信息'],
        rows: [
          ['运营主体', legalValue(SITE_LEGAL.companyName)],
          ['注册地址', legalValue(SITE_LEGAL.address)],
          ['ICP 备案号', legalValue(SITE_LEGAL.icp)]
        ]
      },
      note: '以上信息由运营主体提供；标注「信息补充中」的，将在上线前补齐。'
    },
    {
      id: 'feedback',
      title: '二、在线反馈',
      paragraphs: [
        '登录后进入「我的 → 意见反馈」，选择问题分类并描述具体情况。涉及题目内容、答案或解析错误的，请附题目链接或截图，便于我们定位。',
        '反馈提交后可在反馈列表中查看处理进度与回复。'
      ]
    },
    {
      id: 'service',
      title: '三、客服邮箱与电话',
      table: {
        head: ['渠道', '信息'],
        rows: [
          ['客服邮箱', legalValue(SITE_LEGAL.email)],
          ['客服电话', legalValue(SITE_LEGAL.phone)],
          ['工作时间', legalValue(SITE_LEGAL.workHours)]
        ]
      }
    },
    {
      id: 'data-rights',
      title: '四、数据权利请求',
      paragraphs: [
        '如需查阅、复制、更正、删除个人信息，撤回授权或注销账号，可通过客服邮箱或意见反馈提交申请。',
        '为保障安全，我们可能要求你验证身份。我们将在 15 个工作日内处理并回复；法律法规另有规定的除外。'
      ]
    },
    {
      id: 'report',
      title: '五、违法和不良信息举报',
      paragraphs: [
        '如发现违法、色情、暴力、诈骗、侵权、作弊或其他不良信息，请通过意见反馈或客服邮箱举报，并提供内容链接、截图与说明。',
        '我们将在核实后依法处理，并对举报人信息保密。'
      ]
    },
    {
      id: 'business',
      title: '六、商务与媒体合作',
      paragraphs: [
        '商务合作、内容授权、媒体采访等，请通过客服邮箱联系我们，并在邮件主题中注明「商务合作」「内容授权」或「媒体采访」。',
        '我们不会通过私人账号索要费用或敏感信息，请谨防诈骗。'
      ]
    },
    {
      id: 'address',
      title: '七、地址与备案',
      paragraphs: [
        '注册地址：' + legalValue(SITE_LEGAL.address) + '。',
        'ICP 备案号：' + legalValue(SITE_LEGAL.icp) + '。'
      ]
    },
    {
      id: 'sla',
      title: '八、响应时限',
      bullets: [
        '一般咨询与功能问题：1—3 个工作日内首次回复；',
        '数据权利请求与账号注销：15 个工作日内处理；',
        '侵权投诉：7 个工作日内处理，复杂情形另行告知；',
        '紧急安全事件：我们会在发现后尽快处置，并依法通知受影响用户。'
      ]
    }
  ]
};
