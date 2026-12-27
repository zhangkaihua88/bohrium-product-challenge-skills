# 接入新一批稿件

将 [建表配置](../public/cases/C02/input.json) 或 [修订配置](../public/cases/C03/input.json) 复制到独立任务目录，换成自己的相对路径。命令行显式指定新输出目录。所有 UTF-8 JSON 文件放在该目录内，或放在含 cases 的任务根下。不要修改冻结目录。未提供、尚未读到、访问失败分别用 missing、unread、access_failed。

## 直接沿用上轮成果

假设新任务根下放了上轮案例目录 previous/、更新后的 sources.json、requests.json，input.json 可直接写成

```json
{
  "case_id":"rev2", "mode":"maintain",
  "domain":"材料科学", "subfield":"多孔材料的气体吸附与孔结构表征",
  "source_index":"sources.json", "change_requests":"requests.json",
  "previous_output":"previous", "network_policy":"offline_materials_only"
}
```

自动读 previous/ 中的 terms、pending 和 evidence，保留旧号与合并表。每轮用完整现有摘录重新核查。仅补交新摘录会使旧证据失去依据。若同时提供 existing_library，显式旧表优先，须给 evidence_file。旧表以 terms 数组装主表，可另含 pending 数组、library_version 和 merged_ids。来源和请求见[实例](../public/materials/change-requests.json)。支持 mapping、merge、works、boundary、add、limits。每项新增请求先写目标词，再单独交代比较对象。多目标宜分别写，未知动作保留待办。

## 证据要求

给 [sources 数组](../public/materials/sources.json) 每个入口填 source_id、work_id、citation、doi（可空）、language、url、reading_scope、access_status 和 excerpts。只读 read 入口。每个片段有唯一 excerpt_id、原文 quote、准确 locator。摘录不同语言的对应位置时在同一来源内给相同 parallel_group。中文（英文全称）和英文全称 (缩写) 可直接识别。不要将无关句子标作对应，不剪掉否定、限定词、单位。不读取 PDF、联网获取全文或代替授权确认。来源卡若只有非结构化文字，先留原件，再据实转成摘录。

建表读 brief 的 themes，不读旧表。现有领域规则覆盖微孔、介孔、孔容、孔隙率、比表面积、孔径分布、吸附等温线和吸附回滞环。未覆盖词若在请求和双语括注中同时出现可保留候选，无法归纳的定义交人工核对。规则依赖可辨识的句型，不承诺任意改写或跨语篇推理。缩写需有全称及首字母对应。缺少显式展开时不靠经验猜测。首次在正文引入缩写前仍需排查全文。

更换本地任务无需附清单。自行冻结供复跑时，在根目录 manifest.json 的 sha256 对象写入各相对文件路径和对应 UTF-8 原始字节的 SHA-256。batch 先核验清单，run 记录本轮实际读取文件的指纹。
