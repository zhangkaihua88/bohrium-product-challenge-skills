# 给作者的交付

summary.md 先给可写作用的双语清单，再交代待补、修订和未完成事项。另交以下 UTF-8 JSON 文件。
- terms.json 和 pending.json 按 terms 数组分列，保留词号、两种语言、领域、简称、含义、边界、收录理由与证据号。
- sources.json 记录作品和入口、阅读范围、原句、位置。evidence.json 把证据号、词号与具体入口和片段相连，注明支持哪项判断。
- changes.json 留旧行、新行、合并去向、理由、请求与回执。run-log.json 记实际输入、工具、网络、耗时与局限。
- raw/snapshot.json 保存上述自动输出。若再人工修订，保留原版并另记修订人和差异。
