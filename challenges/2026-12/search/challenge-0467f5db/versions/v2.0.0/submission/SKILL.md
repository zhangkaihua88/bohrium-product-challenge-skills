---
name: research-coverage-audit
description: 检索覆盖率与遗漏分析。按独立已知集核对逐篇命中、数据库与查询缺口，限额补检并复算新增和残余。Use for known-item recall, reference-set audits, missed-paper diagnosis and source-bound supplementary search.
---

# 从已知文献到补检证据

先读原始 `/input/case.json`、`task.md` 和实际材料，确认研究问题、已知集来源、允许的发现范围、查询次数与 `output_contract`。按原案约束执行，只在本地留存证据上工作。Python 3.10+ 标准库，无安装步骤。将 `S` 指向实际 Skill 目录。案例已声明资料角色或附清单时，在工作目录执行以下两步。

```bash
S=/skills/weekly-skill
python3 -B "$S/scripts/caseflow.py" run --root /input --work /app/work --out /app/output
python3 -B "$S/scripts/caseflow.py" check --root /input --out /app/output
```

先看第一条回执、`report.md` 和 `summary.json` 的 `rounds`、`recovery_evidence`、`residual`。逐项核实 `result.json` 中的原始字段及案例标识。`projected` 表示字段已生成，材料的实际状态见 `audit_status`。`passed` 表示回放与已绑定值一致。两者都不能代替原件核验。

## 原案需要映射时

- **needs_binding**。看 `/app/work/input-inventory.json` 的文件、表头和数组路径，按[最小清单](examples/manifest.json)及[字段说明](references/interface.md)写 `/app/work/manifest.json`。在第一条命令加 `--manifest /app/work/manifest.json`。清单里只指向真实数据和已授权查询。若需先诊断，加 `--baseline-only` 生成检查点，在同一锁下补齐计划再去掉该开关。已执行的补检全部保留，更新时计入总额度。
- **needs_projection**。依据回执列出的原始字段和类型，用[指针映射](references/caseflow.md)配合 `caseflow.py project --root /input --out /app/output --map /app/work/map.json`。`check` 同样加 `--map`。需解释的专属字段在投影后按证据手工补齐。核查 `manual_projection_fields`，保留未决项及限制。
- **缺材料、解析失败或契约不兼容**。尽早在 `/app/output/result.json` 保存可证实部分及状态。可在 `/app/work` 用现有工具读取原文、PDF 实页或出版商响应，标明页码、定位及提取限制。禁止从文件名、领域标签或命中结果推定参考资格。没有独立已知集时仍交候选、查询证据和未完成原因，覆盖率留空值。

## 每案必核

1. 以综述、指南、专家清单或给定已知集冻结分母。列出逐篇纳排理由、重复簇、撤稿、版本、权限与冲突依据。已有标识须与实际返回对齐。无全文不等于无书目。无资格结论的记录保留为待定。
2. 分开绑定 `retained` 的真实响应与 `filter` 的本地有序目录。逐库保留原式、字段、日期类型、页数或上限、实际返回和失败原因。完整目录的局部缺口只能说明该快照。引文记录方向、实际种子与边位置。本地导入和发表时间分列。
3. 对每篇初检未确认项，给出具体查询、字段或窗口、记录坐标及证据强度。已执行或强制步骤用 `required: true`。可选择的补检用 `parent` 和 `repairs` 指向实测阻碍。只在确有授权时设置 `local_repair`，例如 `{"parents":["q0"],"allow_fields":["abstract"],"max_limit":25}`。未执行方案、参考元数据推测都不能计为命中。
4. 报告初检和累计的分子、同一分母、区间、逐轮真实新增与重复、额度、停止原因。区分已证漏检找回与原未观测项转为确认。最终遗漏取 `summary.residual`，逐项给出可行动的复核方法。以原协议核实候选筛选、排序和质量依据。优先复核每条新增、冲突与待定项，记录抽查坐标、数量与分歧。只有独立双人复核时才给一致率。
5. 在 `/app/output` 保留 `result.json`、清单、参考锁、`match-matrix.csv`、`audit.json`、摘要和回读回执。结论限本案材料，不能据此断言全库覆盖、真实最新性、全文可得或完整引文图。查[算法与限制](references/method.md)及[示例](references/example.md)。
