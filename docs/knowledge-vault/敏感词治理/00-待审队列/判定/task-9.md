---
type: content_guard_task
task_id: 9
judgment_id: 9
status: pending
priority: 50
created_at: 2026-11-22T21:25:45
---

# 判定 9 待复核

- 场景：forum_comment / 来源 16
- 等级：reviewed，置信度：0.64
- 脱敏摘要：****
- 命中：wcnm, cnm

## 证据链
~~~json
[
  {
    "step": "normalize",
    "detail": "NFKC 全半角归一 + 小写 + 去零宽/分隔符",
    "input_length": 4,
    "compact_length": 4
  },
  {
    "step": "dfa_match",
    "hits": [
      {
        "term_id": 155,
        "term": "wcnm",
        "level": "reviewed",
        "category": "脏话粗口",
        "variant_kind": null
      },
      {
        "term_id": 153,
        "term": "cnm",
        "level": "reviewed",
        "category": "脏话粗口",
        "variant_kind": null
      }
    ]
  },
  {
    "step": "policy_map",
    "clauses": []
  },
  {
    "step": "arbitration",
    "rule": "取最高等级；同等级按政策 priority 排序；置信度不足转人工",
    "level": "reviewed",
    "confidence": 0.64,
    "engine_version": 2,
    "engine_source": "db"
  },
  {
    "step": "decision",
    "decision": "review",
    "reason": "reviewed 级词条只研判不自动处置"
  }
]
~~~

## 复核（勾选一项）
- [ ] 确认违规
- [ ] 误判
- 备注：
