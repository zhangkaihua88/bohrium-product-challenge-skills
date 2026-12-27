# 讨论稿校订 2.0

将整个目录安装为 Skill，入口为 [SKILL.md](SKILL.md)。离线运行，仅用 Python 3.9+ 标准库。[revise.py](revise.py) 读取与重建稿件，[consistency.py](consistency.py) 检查有限的明确矛盾，两者须同目录。文档、代码和演示校样均为本作品编写。判例见 [judgment.md](judgment.md)。

## 两条命令复验

在本目录运行，给每个案例分开工作区和输出区，均置于输入区之外。

```sh
python -B -X utf8 revise.py read --root examples/input
python -B -X utf8 revise.py compose --root examples/input --work trial --plan examples/edits.json --out trial/output/result.json
```

预期结果是完整的“讨论”，旱季两种滤层浊度中位数分别为 1.8 NTU、2.6 NTU，非随机限制、流量阴性结果和雨季复测建议均在。无依据的普遍假设、传感器老化和空泛自我否定移除。打开 trial/output/result.json 看作者得到的成稿、改动和依据。trial/review.json 内有原始替换记录、待复读位置及文件指纹，供本地核对，勿作为第二份交付。

## 处理新稿

1. 在 [case.json](examples/input/case.json) 的 materials 中列相对路径，也可提供 path、material_id 对象。按文件主名 original 和 evidence 取原稿和记录。名称不同给每条命令加 `--draft materials/原稿.txt --source materials/记录.md`，路径按实际填写。长文件可用 `read --lines 1 80` 分页，物理行从 1 起，包括空行。
2. 按入口写 [edits.json](examples/edits.json)。一行或若干连续行可直接写改后稿，局部替换用 before 指原文。原稿与记录分别编号。cite 指向支撑修改的记录行，also 补充未改动的关键依据。可用 `{"file":"materials/记录.md","lines":"3-4","supports":"准确的原句"}` 指定实际文件和短摘引。请始终涵盖主要研究记录。程序会扩到邻近句界，留意未写在同句的限制。作者收到的 changes.evidence 是 evidence 数组的序号，从 1 起。
3. 原样保留范围用 keep_lines 或 keep，可改范围用 only_lines 或 only。没有权限的部分不能动。新稿需要人工核对已列明的权限、逻辑和语气，包括数字未变但对象错配、否定作用范围变化、引文限定及建议被写成已落实的措施。
4. 脚本检查原文定位、证据越界、重复替换、锁定范围、数字来源，遇到原稿和研究记录共同支持的明确限定被反转时会要求回查。仅能识别一些显式的统计符号、紧邻组名的数字、非随机和阴性措辞。多个指标复用数字、复杂否定、正当反向换算等仍可能误报或漏报。它不能证明科学等价。报错后核对原件并改正，勿交旧输出。若材料格式或真实编辑要求超出脚本范围，按入口手工核实后给同样的原生 JSON。材料缺失用 missing，禁止补写未见的原稿。

## 复核与兼容

运行 `python -B -X utf8 selftest.py --work trial`，自测在指定位置创建独立临时目录，用完清理。若需逐处保留完整前后文字，可以沿用 [plan.json](examples/plan.json) 的 check、finish 路径。填写精确的 before、after、理由 why 和按 evidence 顺序编号的 refs。涉及高风险事实时在 verify 写明核过的事实，核对说明不能取代原始记录。

```sh
python -B -X utf8 revise.py check --root examples/input --work trial --plan examples/plan.json
python -B -X utf8 revise.py finish --root examples/input --work trial --plan examples/plan.json --out trial/output/result.json --confirm REVIEW_ID
```

把 REVIEW_ID 换为刚才 check 打印的摘要。请在执行 finish 前读完整候选与改动依据，不要混用不同计划的候选。
