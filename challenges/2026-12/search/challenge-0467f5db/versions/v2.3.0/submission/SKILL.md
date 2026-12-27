---
name: research-coverage-audit
description: Audit literature retrieval coverage and omissions against an independent reference set. Use for known-item recall, cross-database identity, query and source attribution, citation chasing, and verified supplementary gains.
---

# 检索覆盖率与遗漏分析

先从 `/input/case.json` 和 `task.md` 读取研究问题、已知集、检索权限、查询额度和 `output_contract`。以实物核对每一项。优先处理最可能改变结论的地方，即同一篇文献换库后只保留了另一种标识符。

## 先交可复核结果

**已有明确查询记录时直接重放。** 原案给出 `reference_file`、`queries`（每项有 `id, phase, source, query, path`）时，运行以下命令。可选 `identifier_map` 指向事先独立提供的标识对照资料。只用 Python 3.10+ 标准库，无需安装或网络。工作区相对目录分别为 `skill`、`input` 和 `output` 时，命令如下。

```bash
python -B skill/scripts/coverage.py run --root input --case input/case.json --out output
```

读取简短回执和 `report.md`，核对 `result.json` 与 `match-matrix.csv`。原始输入已指出角色时不必另造清单。`additional_fields_or_checks` 中的缺项按原契约补足。运行时按实际位置替换目录，正式入口为 `/skills/weekly-skill/scripts/coverage.py`，中间工作在 `/app/work`，成品在 `/app/output`。

**复杂原件以案例自己的任务为主。** 可直接按下面的核对法完成原格式交付。需要重放字段、窗口、引文或多个补检备选时，按[清单接口](references/interface.md)指向原文件、数组和字段，保留原查询。无需逐行复制文献。已有清单沿用原命令。原始 PDF、表格或出版商页面按实际页码、表行或记录定位。不得根据文件名补造内容。先保存有依据的部分结果，再补缺项。

```bash
python -B skill/scripts/coverage.py run --manifest output/manifest.json --root input --case input/case.json --freeze-to output/reference-lock.json --out output
```

## 每篇只计一次

1. **定分母。** 围绕问题锁定独立的专家清单、综述书目或给定已知集。写明来源、版本和逐篇纳排理由。合并有可靠依据的重复，保留成员。撤稿依协议，全文受限仍可有书目命中。无独立分母时覆盖率为 `null`，仍交已得候选。
2. **先对齐再相减。** 同一张独立对照表用于所有轮次。DOI、PMID、PMCID 只有无冲突的一一关系才可连通。查不到关系时核对题名、首作者、年份和版本。每条命中留下“参考行 → 必要的对照行 → 实际查询返回行”。对照表和引用列表本身不计命中。补检才出现的身份线索单列为待复核，不能悄悄重算初检。保留候选的筛选依据、优先次序和异议。
3. **逐篇解释。** 对每个未确认项，列出来源、查询编号、原式、字段、时间窗或截断位置和核验坐标。把本地可重放的排除条件、仅能推测的术语差异、接口失败和标识冲突分开。留存页无结果只说明该页。引文按实际方向标边。本地导入时间与发表时间分列。
4. **做有效补检。** 针对已证实的限制选一个允许的改动，先查原排名是否已在返回上限之外。只算本轮实际命中减去历次确认并集，同时报告重复与零新增。未执行的建议不算结果。给出补检前后分子、冻结分母、确认漏检、待复核、预算与停止依据。逐条交代最终残余及下一步，不把未观测当确证漏检。
5. **回读。** 参考 `audit.omissions.baseline` 和 `audit.omissions.residual`，不要将已找回者留在最终遗漏中。抽查全部新增、冲突，再核实一条初检命中与一条残余，注明实际核对的数量和分歧。只有独立复判时才给一致率。交付原案要求的 `case_id`、结果、证据、状态、不确定性及变更记录。完成后全量复验。

```bash
python -B skill/scripts/coverage.py check --audit output/audit.json --root input --manifest output/manifest.json --lock output/reference-lock.json --case input/case.json --result output/result.json --out output/contract-check.json
```

`audit_status=partial` 表明仍有未决证据。`manual_review` 需核对未识别的契约约束。详见[方法](references/method.md)及[示例](references/example.md)。
