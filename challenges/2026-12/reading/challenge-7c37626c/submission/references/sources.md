# 方法来源

本版脚本使用 Python 标准库实现。链接记录相近方法、格式标准与工具许可。

| 来源 | 许可证或使用条件 | 采用的做法 |
| --- | --- | --- |
| [Missweety 12 月同题实现](https://github.com/Missweety/bohrium-p4-skills/tree/4713f04dd23412601611acf8577c8addf48609b2/monthly_202612/challenge-7c37626c/submission) | SKILL.md 声明 MIT，仓库检索未返回全局许可 | 对照变量引文和空结果检查。这里按具体节点回读，并让公式对象和最终计算字段一起受检。 |
| [JATS inline-formula](https://jats.nlm.nih.gov/publishing/tag-library/1.4/element/inline-formula.html) | NISO JATS 标签库使用条款 | 将内联式及其备选表示与所在段落关联，区分原文短引和数学转写。 |
| [W3C Presentation MathML](https://www.w3.org/TR/MathML3/chapter3.html) | [W3C 文档许可](https://www.w3.org/copyright/document-license/) | 按节点顺序读取分式、脚标、根式与矩阵。将 semantics 的展示节点和附加注释分开。 |
| [NISO JATS 的 disp-formula](https://jats.nlm.nih.gov/publishing/tag-library/1.4/element/disp-formula.html) | [标签库使用条款](https://jats.nlm.nih.gov/publishing/tag-library/1.4/) | 保留公式容器、标签、替代表达、出版商 ID 和文章中的交叉引用。 |
| [transpect/mml2tex](https://github.com/transpect/mml2tex) | BSD-2-Clause | 参考按树节点分派的转换方法与展示型 MathML 的适用范围。 |
| [asnunes/py-mathml-to-latex](https://github.com/asnunes/py-mathml-to-latex) | MIT | 参考矩阵和围栏的最小回归输入，将树结构和转写结果保留在同一索引。 |
| [bestwishCT/bohrium-12yue 同题目录](https://github.com/bestwishCT/bohrium-12yue/tree/4d0f8c70e21b0aa7724d0683c4825f6cd03e4599/2.5-%E5%85%AC%E5%BC%8F%E8%A7%A3%E6%9E%90%E4%B8%8E%E6%95%B0%E5%AD%A6%E6%8E%A8%E7%90%86) | 固定版本未发现适用许可证声明 | 参考先结构解析、再检查变量及复算的工作顺序。 |
| [CFZWzsc 同题实现](https://github.com/CFZWzsc/bohr-p4-challenge-7c37626c/tree/7f5052e6d036ed836242238ca88cbd9e059f35e9) | MIT | 参考证据及未知字段的核对方法，按运行时契约回读主结果。 |
| [hehekevin 同题实现](https://github.com/hehekevin/boerproduct/tree/c9bc46ae1ab27dc53634a64a29c94f7f7ac9b181/week5/reading-%E6%96%87%E7%8C%AE%E9%98%85%E8%AF%BB/challenge-7c37626c_%E5%85%AC%E5%BC%8F%E8%A7%A3%E6%9E%90/v2/submission) | 固定版本未发现适用许可证声明 | 参考缺失分支的指标核对和符号缺口检查。 |

PDF 路径的可选工具为 Poppler 的 pdftotext 或 PyMuPDF，使用运行环境已预装版本。它们各自适用 [Poppler 许可](https://poppler.freedesktop.org/) 和 [PyMuPDF 许可](https://github.com/pymupdf/PyMuPDF#license)。读不到文字层时按题设用当地的 PDF 渲染工具回看目标页。
