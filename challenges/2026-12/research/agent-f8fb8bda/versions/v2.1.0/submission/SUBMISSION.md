# 从原件到研究判断 v2.1.0

## 好任务

在有限证据下决定是否更换方法，常遇到总体改善、某个条件却恶化的情形。另一篇报告还可能只是同组数据的转述。本作品用于给定材料内的多源研究、筛选、综述、趋势分析及方案评估，让研究者看到结论取决于哪些证据、哪里缺少比较、哪项新测量会改变判断。

## 好作品

复制本目录，按 [SKILL.md](SKILL.md) 使用。Python 3.9+，读 input/，写 work/ 和 output/。文本、JSON、CSV 使用标准库。PDF 需要本地 pdftotext、PyMuPDF 或 pypdf 之一，扫描件另需图像核验。离线运行，无账号要求。软件和材料各按其许可使用。

Agent 负责问题、方向、独立单位、偏倚与边界。脚本按依赖执行检索，保留原件、命中、纳排、短引和重试记录。短材料只需给每条记录的去向与理由。结论和任务要求的其他字段直接写一次。运行 report 时重读原件、重放检索、检查字段、回读交付。工作区的 audit.json 保存错误与复核提示。拆分材料、缺件和原有逐项计算接口见[手册](references/guide.md)。对照长表、OCR 及复杂契约仍须独立核查。

### 合成示例

本地案例目录下放 skill/ 和 input/。在 input/task.md 写“是否各线均降低时延，仅用给定成对记录”。将下列虚构输入写到 input/case.json。

```json
{"case_id":"pilot","records":[{"record_id":"N","trial":"line A","baseline_ms":26,"treatment_ms":21},{"record_id":"S","trial":"line B","baseline_ms":19,"treatment_ms":23}],"output_contract":["case_id","status","main_result","evidence_matrix"]}
```

先执行 `python -B -X utf8 skill/scripts/research.py search --root . --rules "Both lines, paired latency reports" --q "Does latency fall?" "line" --then "Any independent repeat?" "repeat|replicate"`。检查真实数值后将下列示例保存为 work/report.json。

```json
{"main_result":"不支持各线均改善。A 线降低 5 ms [N]，B 线升高 4 ms [S]。拟固定负载成对复测。","evidence_matrix":{"N":["include","A 线配对"],"S":["include","B 线配对"]},"uncertainty":["未见独立重复"]}
```

执行 `python -B -X utf8 skill/scripts/research.py report --root .`，复核 output/result.json。示意输出节选为 `{"case_id":"pilot","status":"complete"}`，主判断保留报告原句。矩阵中对第一条处理时延的定位是 `case.json#/records/0/treatment_ms`，数值为 21。可将动作改为 verify 复跑。

## 好效果

在同样的数字型时延输入上，原版能找到两条记录，但只提取字符串字段，按原始路径引用四个数值均失败。新版可在原流程重放同一笔记，亦可用上面两条命令直接交付，提取四个数值和各自的字段位置。结构化数值按 JSON 解析后的值记录。数值的原始排版、单位、研究可比性及语义仍需回到材料复核。此项本地改进不代表正式案例成绩。

### 来源和维护

保留本项目原有 MIT 声明与契约模块。方法参考 [SWiM](https://www.bmj.com/content/368/bmj.l6890) 的分组与异质性说明、[PaperQA](https://github.com/Future-House/paper-qa) 的局部依据，以及[公开同题流程](https://github.com/chantellebarou-hue/traceable-literature-review)的原件复查。未引入这些项目的代码或论文。更改后测试数值字段、错引、空检索、重复样本及非标准契约。从 Skill 目录运行 `python -B -X utf8 examples/demo.py fresh-demo` 可回放保留的逐项差值与删组分析，目标须为新目录。
