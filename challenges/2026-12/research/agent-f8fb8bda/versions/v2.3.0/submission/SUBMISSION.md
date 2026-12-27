# 从子问题到可交付的研究备忘录 v2.3.0

## 好任务

研究者常需要在相互矛盾的结果中决定是否采用一种方法。即使分析笔记已经写全，最后只允许交少数字段时，反例、限制和下一步比较也容易被留在工作区。这里把每个问题直接写成面向决策者的段落，同时保留能复查该段的原始数据与位置。

## 好作品

复制本目录，按 [SKILL.md](SKILL.md) 使用。默认离线，读取 input/，写入 work/ 和 output/。Python 3.9+，普通文本和结构化记录只依赖标准库。PDF 使用本地 pdftotext、PyMuPDF 或 pypdf 之一，扫描件另需原页核验，各依赖按其许可使用。分表、异常恢复和旧笔记接口在[手册](references/guide.md)。

1. search 按计划分波读取与查询原件，保存协议、实际命中、待筛结果和原文索引。
2. 研究者或 Agent 写实际决策、纳排理由、证据强度和未知项。deliver 根据原文行号附短引，按问题连接正文、查询步骤与证据记录。保留题设字段，若指定同文 Markdown 则同步生成。出现遗漏时可先保存已有段落，后来补齐。
3. 复查原始材料能否支持每句话、反证会改变哪些判断、补测在哪些条件下有用。verify 从原件重放并回读结果和附件。脚本不代替科学判断。

### 最短示例

本地案例根目录下放 skill/ 和 input/。以下为虚构功耗案例。将此 JSON 存为 input/case.json。

```json
{"case_id":"paired","records":[{"id":"N","file":"N.txt"},{"id":"S","file":"S.txt"}],"output_contract":["case_id","main_result","status","evidence_matrix","uncertainty","changes"]}
```

input/task.md 写“判断是否稳定省电，给出下一次测量并交同文 memo.md”。在 input/N.txt 单行写 `At equal load the foil drew 10 W compared with 12 W for the reference.`，input/S.txt 写 `At equal load the foil drew 14 W compared with 12 W for the reference. Meter overdue.`。

执行 `python -B -X utf8 skill/scripts/research.py search --root . --rules "Paired observations at equal load" --q "Uniform gain?" "foil" --then "Calibration error known?" "meter"`。阅读原件后写 work/answer.json，以下为示例填写。

```json
{"main_result":{"Q1":"不能判定稳定省电。N 从 12 降到 10 W [N:L1]，S 从 12 升到 14 W [S:L1]。","Q2":"S 仪表逾期 [S:L1]，但误差量级未报。去掉 S 只余一个试验，建议校准后等负载复测两组。"},"evidence_matrix":{"N":"配对实测","S":"有校准疑点的相反观察"},"uncertainty":["未报告重复测量"]}
```

执行 `python -B -X utf8 skill/scripts/research.py deliver --root . --memo memo.md`。示意输出包含 `{"case_id":"paired","status":"complete"}`，两段正文在 output/result.json 的 main_result 和 output/memo.md 中一致。删去第二段再从空工作区试跑，得到标明未答 Q2 的 partial。补回该段后重新 deliver 即可。

## 好效果

一项本地双来源回放中，原笔记有一条带限制的判断、冲突解释和另一问的缺口与补测。封闭输出未允许单列这些字段。旧构建器只留下结论句，复验仍通过。新版按原键集合保留结论、限定条件、去掉反证后的影响和下一次测量。相同内容可另交可读备忘录。支持原文定位不能保证实验可比或因果成立。此例是交付机制测试，不能据此推算正式成绩。

## 维护

保留本项目原有 MIT 声明。方法参考 [SWiM 分组与异质性报告](https://www.bmj.com/content/368/bmj.l6890)、[PaperQA](https://github.com/Future-House/paper-qa) 的段落证据和[同题原件反查方案](https://github.com/chantellebarou-hue/traceable-literature-review)。无第三方代码或论文随包提供。更新后重测缺件、错引、恢复、附件一致性及封闭契约。原有逐项差值、冲突和删组算例可在 Skill 内使用 `python -B -X utf8 examples/demo.py fresh-demo` 运行，目标为新目录。
