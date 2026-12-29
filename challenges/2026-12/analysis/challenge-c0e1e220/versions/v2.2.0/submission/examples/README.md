# 吞吐量示例（自造）

各 window 对应互不重叠的一批独立任务。count 是有效任务数，mean 和 sd 为批内吞吐均值和样本标准差，单位 MB/s。以 stock 为基准，只有平均提高超过 4 MB/s 且整个同时区间支持时才推荐。

执行 `python -B scripts/stat_case.py --case examples/demo_case.json --out demo --check`。示意结果为 window 06 的相同重导只计一次，6 批共 180 个任务，每组 60 个。stock、delta 和 echo 的均值分别为 104、112.5 和 106.5 MB/s。delta 减 stock 的同时 95% 区间为 [5.687,11.313]，echo 减 stock 为 [−1.217,6.217]。只有 delta 符合要求。查看生成的 `demo/report.md` 和 `demo/pairwise.csv`。不能仅用这两项比较断言 delta 与 echo 有统计差异。

以 echo 为例，10 个任务均值 124，50 个任务均值 103。按任务合并为 (10×124+50×103)/60=106.5。直接平均两个窗口会误报 113.5。
