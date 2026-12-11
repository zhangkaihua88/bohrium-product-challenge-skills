# 统计分析与结果解读（challenge-c0e1e220）

Agentic Science Playground 12 月产品挑战赛 · 科研数据分析赛道。
作品：可被 Agent 调用的统计分析与结果解读 Skill（`statistical-analysis-and-interpretation`）。

## 目录

```text
统计分析与结果解读/
├── challenge-c0e1e220/        平台下载的题面（task.md / challenge.json / config.json）
├── submission/                作品包（只含文本文件，28 个，约 288 KB）
│   ├── SKILL.md               入口：用途、调用、流程、异常表、边界
│   ├── scripts/               stat_case.py · stat_analysis.py · stat_io.py · contract.py · check_result.py
│   ├── references/            方法口径 / 契约映射 / 常见误用 / 七类情形
│   ├── examples/              合成最小示例 + 示意输出（非正式答案）
│   ├── SUBMISSION.md           好任务 / 好作品 / 好效果
│   ├── README.md · requirements.txt · GITHUB_URL.txt
├── validation/                本地验证（公开数据、金标准复核、鲁棒性、配对增益、轨迹）
└── versions/v1.0.0-draft/     首版预检回执
```

## 快速开始

```powershell
# 载入赛区密钥（每次新终端都要）
$env:PLAYGROUND_TOKEN = (Get-Content -LiteralPath '../.secrets/playground_token.txt' -Raw -Encoding UTF8).Trim()
```

```bash
# 运行 Skill（官方环境）
python3 "$SKILL_DIR/scripts/stat_case.py" --case /input/case.json --out /app/output --work /app/work
python3 "$SKILL_DIR/scripts/check_result.py" --result /app/output/result.json --out /app/output
```

## 本地验证

```bash
python validation/run_trials.py     # 5 案例：流水线 + 独立回读
python validation/verify_stats.py   # scipy/pandas 金标准复核
python validation/robustness.py     # 6 类异常输入，须 exit 0
python validation/run_pairs.py      # 基线 vs Skill 配对覆盖率
```

结果与复盘见 [`validation/调研与验证.md`](validation/调研与验证.md)。

## 预检

- `playground trace validate --trace validation/genuine-trace.jsonl` → `valid=true`
- `playground submit --challenge-id challenge-c0e1e220 --outputs submission --trace validation/genuine-trace.jsonl --dry-run` → `status=dry_run`
- 回执：[`validation/preflight.json`](validation/preflight.json)

> 首版本地自评 77–83（未含 GitHub +5），**非官方分数**。正式提交需先发布 GitHub 并匿名核验链接；本轮未提交。
