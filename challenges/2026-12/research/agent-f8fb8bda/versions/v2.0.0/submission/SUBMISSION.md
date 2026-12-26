# 可回查的深度研究 v2.0.0

## 好任务

手上几篇报告能否支持下一步投入？同一批样本可能以不同编号出现。论文的摘要、表格和后来的转引也可能给出不同数字。研究者需要知道哪组原始证据左右判断、缺什么对照、现有预算能否补齐。这个 Skill 面向有边界的多源研究、证据综述、前瞻筛选、趋势和选题，保留支持与反例各自的原文位置。

## 好作品

入口为 [SKILL.md](SKILL.md)。复制本目录，保留 scripts、references、examples。需要 Python 3.9+，读 input/，写 work/ 和 output/。文本工作流只用标准库，无需账号，离线运行。PDF 可用 pdftotext、PyMuPDF 或 pypdf，扫描件需另行图像核验。各工具、论文按各自许可使用。本作不分发第三方软件或论文。

1. 案例放在 input/case.json，要求放在 input/task.md，原件置于 input/ 内。从案例目录运行 `python -B -X utf8 skill/scripts/research.py scan --root .`。在平台使用 `python3 -B /skills/weekly-skill/scripts/research.py scan`。下两步只替换动作。
2. 根据问题写 work/plan.json，先定可证伪问题、纳排、依赖和停止条件，再运行 search。记录表与原件表可按唯一来源标识连接。核对绑定和实际检索结果，逐条读材料，不用命中次数代替证据强度。
3. 批量写 work/notes.json，运行 finish。脚本从原件重放检索和计算，检查引文与契约。Agent 决定可比性、因果边界、偏倚与异议如何改变决策。在 output/result.json 核对原 ID、主判断、证据矩阵、状态、限制、变更及题定字段。另交题目指定的附件。受限、缺件或解析失败保留部分结果，回看 work/research/audit.json 后修订重跑。

[操作手册](references/guide.md) 有双表绑定、检索重试、复杂字段、短引、逐句差值及资源预算格式。记录、可读来源、独立单位分别计算。查询与判断按子问题互查，结论可只选一行证据里的目标摘录。跨论文差值把两个操作数分别绑定到原始摘录。比较方向在同条件下按独立单位依次删除复算。多项资源给出能完成的整组数和瓶颈。语义蕴含、潜在数据重用、跨实验可比性和最小样本量仍需专业判断。

### 最小调用示例

从 Skill 目录运行 `python -B -X utf8 examples/demo.py demo-work`，最后一项指定一个不存在的新目录。[可编辑示例](examples/demo.py) 创建独立合成输入，运行 scan、search、finish，断言原文、两站差异、整组删除和机时核算。输入为三条记录、两份短报告，北站 5 对 4 W，南站 3 对 4 W 且仪表疑有漂移。总机时 16 小时，调试 4 小时，每站两种条件各 2 小时。

下列为示例输出节选。

```json
{"case_id":"invented-rigs","status":"complete","main_result":"Do not assume a consistent gain. Rig N gained 1 W [R1], S lost 1 W [R2]. Verify meter bias before scaling."}
```

核对 findings 中的处理组差值、evidence_matrix 中各站的对照差值和 proposal.budgets 的最大配对数。去掉南站只剩单站正向结果，无法证明独立复现。最多再安排 3 组测试，功效尚未验证。

## 好效果

以同一合成台架问题、分开的六条记录与五份原件、相同两组检索测试。初版在未手工绑定下只查到目录，两组均未检出正文。新版联结原件后，热阻条件命中 5 条记录，泵压或振动命中 2 条，含重复导入和待筛的模拟条目。原版可通过逐条指定原件恢复。这里的收益是减少手工绑定，不能据此推算综述质量或整体耗时。

另将一条推断的反例换成支持记录本身，初版仍生成完整结果。新版拒绝构建并保留之前的交付。重放时可在新示例的 work/notes.json 中把第二个 claim 的 against 改成 ["R1"]，用同一目录重跑 build 检查报错。样例只演示接口和局部机制。正式案例与对照由平台独立运行。

## 来源与维护

本作沿用本项目 v1 检索、契约与测试思路，契约模块早期来源为本账号的[文献研究质量评价](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-bace1c46-v1.0.0/challenges/2026-12/search/challenge-bace1c46/submission)，保留 MIT 声明。公开方法参考 [PaperQA](https://github.com/Future-House/paper-qa) 的分段依据、[Open Deep Research](https://github.com/langchain-ai/open_deep_research) 的有界规划和[同题分阶段执行器](https://github.com/starbilibili/bohr-skill-deep-research) 的紧凑交付。未复制这些外部项目的代码。修改后应重新跑示例、歧义来源、错引、重复样本、反证、缺件和不同输出契约，并核对实际文件。
