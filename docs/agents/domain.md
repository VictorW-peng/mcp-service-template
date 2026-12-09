# Domain Docs

工程技能探索代码库时应如何消费本仓库的领域文档。

## 探索前先读

- 根目录 **`CONTEXT.md`**，或
- 若存在根目录 **`CONTEXT-MAP.md`**：它指向每个上下文的 `CONTEXT.md`，读取与主题相关的那些
- **`docs/adr/`**：读取与你即将改动的领域相关的 ADR；多上下文仓库还要看 `src/<context>/docs/adr/`

这些文件不存在时**静默继续**，不要提示缺失，也不要主动建议创建。`/domain-modeling` 技能（经 `/grill-with-docs` 与 `/improve-codebase-architecture` 到达）会在术语或决策真正被敲定时按需创建。

## 文件结构

单上下文（大多数仓库）：

```
/
├── CONTEXT.md
├── docs/adr/
│   ├── 0001-event-sourced-orders.md
│   └── 0002-postgres-for-write-model.md
└── src/
```

多上下文（根目录存在 `CONTEXT-MAP.md`）：

```
/
├── CONTEXT-MAP.md
├── docs/adr/                          ← 系统级决策
└── src/
    ├── ordering/
    │   ├── CONTEXT.md
    │   └── docs/adr/                  ← 上下文级决策
    └── billing/
        ├── CONTEXT.md
        └── docs/adr/
```

## 使用词表的词汇

输出中命名领域概念（议题标题、重构提案、假设、测试名）时，使用 `CONTEXT.md` 定义的术语，不要漂移到词表明确回避的同义词。

需要概念但词表里还没有，是一个信号：要么你在发明项目不用的语言（重新考虑），要么存在真实缺口（记下来交给 `/domain-modeling`）。

## 标记 ADR 冲突

若你的输出与现有 ADR 矛盾，明确暴露出来，而不是悄悄覆盖：

> _与 ADR-0007（事件溯源订单）矛盾，但值得重开，因为……_
