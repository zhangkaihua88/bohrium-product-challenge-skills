"""Synthetic film example. Run inside or outside the skill directory with one output path."""
from pathlib import Path
import sys
from papers import Papers
g=Papers(Path(__file__).resolve().parent/'examples/input','薄膜试验的 IR 指称和峰值')
g.auto()
g.alias('A#p1','infrared imaging','IR','作者写明括注，保留原文的非常规简称')
g.share('infrared imaging','原文均用于薄膜成像，限方法概念')
g.edge('A#p4','IR','reduces','noise',mode='cited',attributed_to='A prior study',modality='might')
g.contrast('e2','e3','conflict','同篇同名样本同温度，正文和表注不同，仍需查勘误')
g.ask('两篇共用哪项技术？',kind='shared',type='method')
g.ask('IR 各指什么？',kind='resolve',term='IR')
g.ask('哪些读数有逐字证据？',relation='measures')
g.ask('原文是否直接证明降低噪声？',relation='reduces',mode='direct')
g.ask('有哪些未做的测量？',mode='negated')
g.ask('哪些判断受原文矛盾影响？',kind='conflicts')
g.save(sys.argv[1],
    'A#p1 与 B#p1 均使用红外成像。甲文 300 K 下 8 与 9 mV 的分歧尚未解决（A#p2、A#p3）。乙文 320 K 下的 4 mV 独立报告（B#p2）。',
    uncertainty=['降噪只有转述，不能认定实测。乙文的 IR 是绝缘电阻，B#p3 明示未测。'])
