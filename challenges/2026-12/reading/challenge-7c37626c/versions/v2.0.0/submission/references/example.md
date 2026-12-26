# 一次命令检查完整示例

在 Skill 根目录运行以下命令。示例仅使用自造的长度标定材料。目录须为新路径，省略目录时在临时文件夹自测。

~~~sh
python3 -B scripts/example.py calibration-demo
~~~

示例的 calibration-demo/input 目录含原始 XML 与案例，work 包含索引与 checks.json，output/result.json 是观测行的示意交付。示例中 s=(h−b)/(h+b)，s=25 %、b=3 cm、报告 h=50 mm。h、b 均为正长度。由 s(h+b)=h−b 得 (1−s)h=(1+s)b，在 h+b≠0 且 s≠1 时可除以 1−s，得到 50 mm，原式两侧均为 1/4。正长度还要求 −1<s<1。程序也测试基准缺失、无解、同一行重复赋值和截掉百分号，完整核验记录保存在工作目录。可重新读取并核查示例。

~~~sh
python3 -B scripts/equations.py read contrast --case calibration-demo/input/case.json --work calibration-demo/work --row observation --solve h --unit mm
python3 -B scripts/equations.py audit --case calibration-demo/input/case.json --work calibration-demo/work --result calibration-demo/output/result.json
~~~

# 手动构造输入

以下是演示输入和示意产物。Windows 下可用 `python` 执行相同脚本。将下面两个文本存入同一 `demo-input` 目录。

`demo-input/case.json`

~~~json
{
  "case_id":"example-speed",
  "task_instruction":"解释式 (1)，以题设 d=10 m 与 t=2 s 复算。",
  "output_contract":{"status":"string","formula":"object","variables":"array","calculation":"object","sources":"array"}
}
~~~

`demo-input/demo.xml`

~~~xml
<article xmlns:m="http://www.w3.org/1998/Math/MathML"><body>
  <p id="definitions">Here v is mean speed, d is distance in m, and t is elapsed time in s.</p>
  <disp-formula id="f1"><label>(1)</label><m:math><m:mrow>
    <m:mi>v</m:mi><m:mo>=</m:mo><m:mfrac><m:mi>d</m:mi><m:mi>t</m:mi></m:mfrac>
  </m:mrow></m:math></disp-formula>
</body></article>
~~~

在 Skill 根目录运行，查看索引和 `f1`。复制 [复算指南](replay.md) 的演示计划到 `demo-work/plan.json`，把 formula_key 改为 `demo.xml#/article[1]/body[1]/disp-formula[1]`。

~~~sh
python3 scripts/equations.py index --case demo-input/case.json --work demo-work
python3 scripts/equations.py show --work demo-work f1
python3 scripts/equations.py replay --work demo-work --plan demo-work/plan.json
~~~

根据输入契约组织结果。下列示意保存为 `demo-work/result.json`，再运行 `python3 scripts/equations.py audit --case demo-input/case.json --result demo-work/result.json`。

~~~json
{
  "case_id":"example-speed",
  "status":"success",
  "formula":{"id":"f1","latex":"v=\\frac{d}{t}","condition":"t>0 for elapsed time","basis":"mathematical condition on (1)"},
  "variables":[
    {"symbol":"v","definition":"mean speed","basis":"reported","unit":"m/s","unit_basis":"derived from d/t"},
    {"symbol":"d","definition":"distance","basis":"reported","unit":"m"},
    {"symbol":"t","definition":"elapsed time","basis":"reported","unit":"s"}
  ],
  "calculation":{"status":"computed","value":"5","unit":"m/s","intermediate":"10 m / 2 s","basis":"case assumption"},
  "sources":[
    {"file":"demo.xml","locator":"disp-formula[@id='f1']"},
    {"file":"demo.xml","locator":"p[@id='definitions']","quote":"Here v is mean speed, d is distance in m, and t is elapsed time in s."},
    {"file":"case.json","locator":"/task_instruction","quote":"d=10 m 与 t=2 s"}
  ]
}
~~~
