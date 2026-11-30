---
type: content_guard_task
task_id: 2
judgment_id: 2
status: pending
priority: 50
created_at: 2026-11-13T16:47:46
---

# 判定 2 待复核

- 场景：forum_post / 来源 3
- 等级：reviewed，置信度：0.62
- 脱敏摘要：(无标题) <p>**</p>
- 命中：sb

## 证据链
~~~json
[
  {
    "step": "normalize",
    "detail": "NFKC 全半角归一 + 小写 + 去零宽/分隔符",
    "input_length": 15,
    "compact_length": 7
  },
  {
    "step": "dfa_match",
    "hits": [
      {
        "term_id": 154,
        "term": "sb",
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
    "confidence": 0.62,
    "engine_version": 1,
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
