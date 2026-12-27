# 逐项复核研究取舍 v2.2.0

## 好任务

有些决策只差一份更正。旧读数和勘误并列时，选择有利数字会改变结论。同一批对象在论文、摘要和后续研究里出现多次，也可能看起来像独立重复。研究者需要知道具体哪个结果仍然有效、在哪个条件成立、什么新数据能改变选择。

## 好作品

复制本目录。入口为 [SKILL.md](SKILL.md)。以给定材料为边界，适用于多源综述、筛选、趋势和选题。Python 3.9+，读 input/，写 work/、output/。文本和表格用标准库。PDF 需本地 pdftotext、PyMuPDF 或 pypdf 之一，扫描页另需图像回核。不安装软件、不联网。依赖各按本身许可使用。

1. 用真实问题调用 scripts/brief.py，检查短引、来源和更正关系。脚本实查材料，提供可继续编辑的结果、原文位置、分层差值、独立单位及逐组删除后的范围。遇到更正分叉或去向不明先复核。
2. 在 work/review.json 的已有数据上修订纳排、补本案判断，按原契约输出 output/result.json 并回读。Agent 负责单位、可比性、相反证据、局限和条件变化后的建议。没有实测结果或权限时明确限制。细节和原有工作流见[手册](references/guide.md)。

### 最小示例

将本目录命名为 skill。下面为一项虚构功耗问题的 input/case.json。input/task.md 可写“核对两份文件能否证明两个批次都省电”。

```json
{"case_id":"power","records":[{"record_id":"P","kind":"test","lot":"L","control_W":12,"treated_W":9},{"record_id":"R","kind":"correction","lot":"L","control_W":12,"treated_W":13,"replaces":"P"}],"output_contract":["case_id","main_result","evidence_matrix","status","uncertainty","changes","search_log"]}
```

在含 input/ 和 skill/ 的目录执行 `python -B -X utf8 skill/scripts/brief.py --root . --q "两份是否都为实测？" "test|correction" --then "哪些需要更新？" "replaces"`。打开 work/review.json，确认 R 替代 P，同一批次。以下为读后填写的示例，可存为 work/finish.py，从案例目录执行 `python -B -X utf8 work/finish.py`。

```python
from pathlib import Path
import json
r=json.loads(Path('work/review.json').read_text('utf8'))
r.update(main_result='不能。L 批原报省 3 W [P]，更正为 12 对 13 W，即多用 1 W [R]。需另批配对复测。',
         uncertainty=['只有一个有效批次。'],status='complete')
p=Path('output/result.json')
p.write_text(json.dumps(r,ensure_ascii=False),encoding='utf8')
assert json.loads(p.read_text('utf8'))==r
```

示意输出含一个 L 批，当前差值 −1 W，删去 L 后无可比较观测。脚本生成的行分类是初筛，不能独自证明两段原文语义一致。

## 好效果

初版在两批功率读数的合成对照中能定位原句，却没有把明确替代关系用于检查。一份故意沿用被更正正向读数的笔记仍能构建和回放。新版在相同输入与笔记上会拒绝过时的直接证据。新流程允许将旧值留在矩阵内，单独标出当前记录，比较只使用现行观测。更正信息只藏在散文或只适用部分终点时，必须人工确定替代范围。此处为机制对照，无正式成绩推断。

### 来源和维护

保留本项目原有 MIT 声明、契约和可回放示例。参考 [Cochrane 关于合并同一研究多份报告的说明](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-04)及[公开同题方案](https://github.com/chantellebarou-hue/traceable-literature-review)的反向核对做法，自行实现，没有分发第三方源码或论文。更新时测试更正链、不同条件、冲突、缺件和原契约。旧有算例可在 Skill 目录以 `python -B -X utf8 examples/demo.py fresh-demo` 重放，目标为新目录。
