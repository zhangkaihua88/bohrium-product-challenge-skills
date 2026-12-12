# 可复跑示例

以下为合成调用示例，非正式案例。使用空目录，S 指向 Skill 绝对路径。环境为 Python 3.9+、TeX Live 的 pdfLaTeX 和 Poppler。无需 pip 包，已装 jsonschema 时额外检查 JSON Schema。脚本和示例均为本作品自带文本，随 Skill 一起用于本任务和本地复验，TeX 发行版、字体和外部程序遵循各自许可。

~~~sh
mkdir -p input output/src work
echo '{"case_id":"demo","output_contract":["case_id","paper","sources","changes","status","uncertainty"]}' > input/case.json
echo 'Run A measured 4.20 ms.' > input/note.txt
cat > output/src/main.tex <<'TEX'
\documentclass{article}
\begin{document}
Run A measured \(4.20\,\mathrm{ms}\).
\end{document}
TEX
python3 "$S/scripts/texproof.py" output/src --out output/proof
cp output/proof/main.pdf output/main.pdf
echo '[{"source":"note.txt","quote":"4.20 ms","tex":"main.tex","anchor":"4.20","pdf":"4.20"}]' > work/pins.json
echo '{"case_id":"demo","paper":"src/main.tex","sources":["note.txt L1 → main.tex L3, p1"],"changes":["Set the unit upright"],"status":"partial","uncertainty":["Visual check pending"]}' > work/final.json
python3 "$S/scripts/seal.py" input/case.json work/final.json --src output/src --pdf output/main.pdf --build output/proof --pins work/pins.json --save output/result.json
~~~

示意输出为 status=compiled、两轮 pdflatex、errors 为空、第一条 pin 命中第 1 页。人工看完 PDF 并确认要求后再按契约更新状态。pins 为非空数组，source 相对输入目录，quote 为 UTF-8 原文或 PDF 提取文字中的连续短引，tex 相对源码目录，anchor 为非注释原始源码片段，pdf 可选且须能从版面提取。重复短引尽量加上下文。公式转码、图片和内容推导用原页人工核实，无法匹配时保留未决说明。

复验时可把源码数值改成 4.02 再重编。即使编译仍成功，原 pin 也应报目标不符。若未重编，校验还应报告源码指纹已改变。回查点只说明片段存在，不能代替上下文、行列关系或事实推导。


可给 pin 增加 "verbatim":["4.20"]，要求该字符串同时出现在 quote、anchor 和给出的 pdf 片段中。表格尽量用包含行名和完整数值的片段，逐行设置。公式推导另记计算过程和页图依据。正文引用另对照原始 .bib 和成品条目，未变更的类文件或书目可核对前后文件哈希。保存时，对于 manuscript、paper、pdf 等常见文件字段和 artifacts 路径列表，按 --save 所在目录解析；其他字段名和移交方式请自行核查。

首次保底可执行 python3 "$S/scripts/seal.py" input/case.json work/early.json --partial --save output/result.json。仅当契约允许 status 为 partial 且目标尚不存在时使用。特殊契约请直接照原要求记录部分交付。


## 原样数据表的可选整表复核

若 input/observations.tsv 有带表头的 group、n 和 mean 三列，表格逐行原样转写到 src/results.tex，可将下面数组保存到 work/tables.json，给上面的 seal 命令追加 --tables work/tables.json。

~~~json
[{"source":"observations.tsv","tex":"results.tex","columns":["group","n","mean"]}]
~~~

按列给出与正文一致的顺序，首列选唯一行名。逐行寻找精确数值和文本，要求在源码和 PDF 各唯一命中一行。只适用于未换算、未跨行且文字可提取的表格。它不检查额外列、额外行或表头单位。另核对行列总数、缺失值、列标题、脚注和样本定义。换算或多级表头应保留原行号、公式和人工回读记录。若提取发生连字、负号错码或文本重排，检查渲染图后说明差异。

