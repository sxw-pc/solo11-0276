# 故障域策略分发与离线节点回执庭

# 项目生成提示词：故障域策略分发与离线节点回执庭

面向集群运维和安全策略负责人实现独立可运行的云原生控制面素材源项目。集群策略需分发至多个故障域；离线节点、不同代际 ACK 与紧急例外可能让部分域继续执行旧规则，平台必须给出真实生效范围。边界：合成节点策略与离线回执，不推送真实网络策略或访问真实集群。

技术栈：Python 3.11+ 标准库、SQLite、unittest；`python -m policyspread` 单命令启动。所有写操作采用 SQLite IMMEDIATE 事务，业务请求按对象 UID、代际与内容摘要幂等；冲突、乱序、部分失败与迟到回执保留原始证据。



## 业务入口与持久状态

| 子系统 | 对象与决定 | 持久实体 |

| --- | --- | --- |

| 策略版本簿 | 策略版本和适用故障域及其关联业务凭据：裁定某域应执行哪一代策略 | policies, policy_scopes, approvals |

| 分发追踪庭 | 节点投递和 ACK及其关联业务凭据：裁定节点是否已安装正确代际 | nodes, deliveries, node_acks |

| 域生效仲裁台 | 故障域覆盖和紧急例外及其关联业务凭据：裁定哪一故障域可宣称新策略生效 | domain_cases, exception_leases, effective_receipts |



## 离线运行

在项目根目录执行以下命令。所有输入均为合成样例，SQLite 数据库由命令首次运行时初始化。

`python -m policyspread policy --db state.sqlite --fixture fixtures/policy_normal.json`

`python -m policyspread policy --db state.sqlite --fixture fixtures/policy_failure.json`

`python -m policyspread delivery --db state.sqlite --fixture fixtures/delivery_normal.json`

`python -m policyspread delivery --db state.sqlite --fixture fixtures/delivery_failure.json`

`python -m policyspread effective --db state.sqlite --fixture fixtures/effective_normal.json`

`python -m policyspread effective --db state.sqlite --fixture fixtures/effective_failure.json`

`python -m policyspread demo --db demo.sqlite`

`python -m policyspread replay --db demo.sqlite`

`python -m policyspread ackcode --db state.sqlite --input '{"event_id":"codebook-day","fixture":"fixtures/ack-codes.json","shift":"day"}'`

`python -m unittest discover -s tests -v`



正常与失败 fixture 可按上述顺序在同一数据库中执行。demo 按完整业务依赖顺序加载 `fixtures/path.json`；建议对 demo 使用空数据库路径。

每条命令必须有唯一 `event_id`。同一编号及内容重试返回原结果；同一编号不同内容返回 `event_identity_conflict`。事件输入、结果与业务表在一个 `BEGIN IMMEDIATE` 事务中写入。

`ackcode` 工单为离线读柜自动排标签：工单只携带班次底单（内联 `case` 或 `fixture` 路径加 `shift`）与柜位授权，不附预算好的分配。控制器仅从实入安装账（`p.status='active'` 且 `d.status='acked'` 的 `installed` ACK）解析短标签，按“同站同标、同柜异标、字节须在该站硬件白名单内”求标签种类最少的着色，同数时取按站 ID 排序的字典序最小标签序列，再逐柜真校验读回；任一柜冲突或白名单不支持即整单不启用。同一 `event_id` 冷查回放已签裁定；策略撤销后旧配置不再解码，新排单实退 `receipt_sources_missing`。携带 `assignment` 的工单仍走原 `mount` 手填路径。

replay 从原始事件重建独立内存数据库，比较每条决定和所有业务表；它校验的是本地确定性，不代表已接入真实 Kubernetes、云平台或硬件。



## 运行边界

合成节点策略与离线回执，不推送真实网络策略或访问真实集群。
