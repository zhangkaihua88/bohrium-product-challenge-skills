自造演示。任务主表 measurements.txt 用逗号分隔，job 是唯一文本键，pool 表示资源池。costs.csv 的 transaction 是唯一事件号，完全相同的重复导入只算一次；每行 cost 是 CPU 秒数。无明细的任务表示完全复用，消耗为零。比较每个任务的总消耗，报告 B 减 A，并解释直接按事件均值比较的影响。
