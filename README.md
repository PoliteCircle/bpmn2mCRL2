# bpmn2mCRL2

## 项目说明

本仓库公开了论文中使用的协作业务流程形式化验证原型系统、规模化实验生成程序、案例模型和实验结果。仓库内容用于复现 PAIS 遗留系统跨组织协作场景下的设计时验证、性质相关缩减和有限执行迹检查。

代码实现了以下处理流程：

1. 读取并预处理 BPMN collaboration 模型。
2. 提取参与方子流程、活动和跨参与方消息流。
3. 将参与方流程转换为结构化流程树，并构造协作行为表示。
4. 将流程树转换为 mCRL2 进程模型。
5. 将 ConDec 业务约束转换为模态 $\mu$ 演算公式。
6. 调用 mCRL2 工具链完成模型线性化、PBES 生成和性质求解。
7. 根据目标业务约束构造性质相关缩减模型，并比较缩减前后的验证结果。
8. 使用有限最大执行迹语义检查缩减前后的可观察行为是否保持一致。

扩展会话类型、消息同步和性质相关缩减等论文中的形式化概念，在程序中通过流程树、参与方限定活动、消息流和协作行为等中间表示衔接 BPMN 模型与 mCRL2 模型。

## 运行环境

实验在 Windows PowerShell 环境下运行，建议使用 Python 3.10 或更高版本。Python 依赖记录在 `requirements.txt` 中，主要包括 `pm4py` 和 `psutil`。

安装依赖：

```powershell
python -m pip install -r requirements.txt
```

实验还需要安装 mCRL2，并将以下可执行文件加入 `PATH`：

```text
mcrl22lps
lps2pbes
pbes2bool
lps2lts
lpsinfo
pbesinfo
```

检查工具是否可用：

```powershell
Get-Command mcrl22lps
Get-Command lps2pbes
Get-Command pbes2bool
Get-Command lps2lts
Get-Command lpsinfo
Get-Command pbesinfo
```

如果上述命令无法找到对应程序，应先配置 mCRL2 的 `bin` 目录，再运行实验脚本。实验脚本会直接调用这些外部工具，不会自动安装 mCRL2。

## 目录结构

```text
.
├── bpmn2mcrl2/                          # 核心源代码包
│   ├── main.py                          # BPMN 解析和 mCRL2 模型生成
│   ├── property_reduction.py            # 性质相关缩减
│   ├── rpst2proc.py                     # 流程树到 mCRL2 进程转换
│   ├── condec.py                        # ConDec 约束转换
│   ├── trace_semantics.py               # 有限最大执行迹语义检查
│   ├── bpmnco2bpmns.py                  # 协作 BPMN 拆分工具
│   ├── bpmn2rpst.py                     # BPMN 到流程树工具
│   └── compatibility.py                 # 原型兼容性示例
├── experiments/                         # BPMN 案例、约束和规模化基准
│   ├── verification_scale/              # 六档规模化验证基准
│   ├── possible_response_example/       # 排他网关响应约束示例
│   ├── qingdao_port/                    # 完整青岛港出口协作流程
│   └── 其他实际案例目录/
├── results/                             # 已生成的模型、日志和实验结果
│   ├── possible_response_example/       # 快速验证结果
│   ├── verification_scale/              # 基础规模化验证结果
│   ├── verification_reduction/          # 缩减对比实验结果
│   └── verification_real_cases/         # 实际案例和青岛港结果
├── scripts/                             # 可复现实验入口
├── tests/                               # 单元测试和实验产物检查
├── requirements.txt                     # Python 依赖
├── README.md                            # 项目和实验说明
└── tmp/                                 # 运行时临时文件
```

核心模块集中在 `bpmn2mcrl2/` 中，实验脚本只负责组织输入、调用模块和汇总结果。`experiments/` 保存可作为输入的 BPMN 与约束文件，`results/` 保存可复核的正式产物，`tmp/` 只保存运行时临时文件。每个实际案例目录下的 `tmp/` 和 `tmp_mcrl2project/` 也属于运行产物，分别用于保存拆分 BPMN 和 mCRL2 工程文件。

## 快速验证

仓库提供了一个排他网关示例，用于验证“必然响应”和“可能响应”两个性质。

```powershell
python -B scripts\demo_possible_response.py
```

预期输出：

```text
必然响应: False
可能响应: True
与预期一致: True
```

运行结果写入：

```text
results/possible_response_example/
```

其中包括拆分后的 BPMN 文件、mCRL2 规范、MCF/PBES 性质文件、AUT 状态空间和 `verification_results.json` 报告。

## 实验一：生成规模化基准

规模化基准由六档模型组成，规模从 `scale_01` 增加到 `scale_06`。每档模型包含不同数量的参与方、活动、消息流、排他结构、并行结构和跨参与方链式依赖，并嵌入五类 ConDec 约束的正、负对照：

- `responded_existence`
- `coexistence`
- `response`
- `precedence`
- `succession`

生成或更新六档基准：

```powershell
python -B scripts\generate_verification_benchmark.py
```

生成结果位于：

```text
experiments/verification_scale/
```

其中 `manifest.json` 保存各档模型的规模配置和 BPMN 文件摘要，`scale_01/` 至 `scale_06/` 保存具体 BPMN 模型和约束定义。

运行基础规模化验证：

```powershell
python -B scripts\benchmark_verification_scale.py --repetitions 5
```

结果写入：

```text
results/verification_scale/
```

该实验对每档模型重复执行指定次数，记录 BPMN 转换、mCRL2 线性化和属性验证耗时，并在首个规模模型中保存一个反例证据。

## 实验二：验证性质相关缩减

该实验比较完整协作模型和性质相关缩减模型的验证结果与资源消耗。默认配置为：

- 每档模型预热 2 次；
- 正式重复 20 次；
- 使用固定随机种子 `20260810`；
- 对完整模型和缩减模型采用平衡的执行顺序；
- 每档包含 10 条业务约束；
- 首次正式运行额外记录 LPS、PBES 和 LTS 规模指标。

运行命令：

```powershell
python -B scripts\benchmark_verification_reduction.py `
    --warmups 2 `
    --repetitions 20 `
    --random-seed 20260810 `
    --state-timeout-seconds 60
```

结果写入：

```text
results/verification_reduction/
```

主要文件如下：

```text
verification_reduction_results.json       # 完整实验记录和逐次测量结果
verification_reduction_summary.csv        # 按规模汇总的结果
verification_reduction_by_property.csv    # 按业务约束汇总的结果
reduced_models/                           # 每条约束对应的缩减模型
```

每个 `reduced_models/<scale>/<constraint>/` 目录包含：

```text
behavior.rpst          # 缩减后的流程树和消息流
specification.mcrl2   # 缩减模型对应的 mCRL2 规范
reduction.json         # 保留活动、保留原因和消息流审计信息
```

完整模型路径只构造并线性化一个模型，再对多条约束分别生成 PBES 并求解；缩减模型路径则针对每条约束单独构造、线性化和验证对应的 $C_\varphi$。模型检查时间包括 `lps2pbes` 和 `pbes2bool`，显式 LTS 生成只用于首个代表性运行的状态空间统计，不计入常规端到端计时。

## 实验三：八个实际案例

实际案例实验覆盖以下八个案例：

```text
airport_pass
company_client
concrete_casting
credit_scoring
easy_example
qingdao_port_simple
quote_order
self_service_restaurant
```

默认配置为每个案例预热 2 次、正式重复 20 次，并比较完整模型和性质相关缩减模型的验证结果。

运行命令：

```powershell
python -B scripts\benchmark_real_cases.py `
    --warmups 2 `
    --repetitions 20 `
    --random-seed 20260810 `
    --state-timeout-seconds 30
```

结果写入：

```text
results/verification_real_cases/
```

主要文件如下：

```text
real_case_results.json       # 八个案例的逐次运行记录
real_case_summary.csv        # 案例级汇总
checkpoints/                 # 各案例的断点记录
reduced_models/              # 各案例各条约束的缩减模型
```

默认不生成实际案例的完整 LTS 文件，以减少运行时间和磁盘占用。如需收集状态空间信息，可增加：

```powershell
python -B scripts\benchmark_real_cases.py `
    --warmups 2 `
    --repetitions 20 `
    --collect-state-space
```

## 实验四：完整青岛港案例的资源受限验证

`qingdao_port` 是仓库中规模最大的实际协作案例，包含 9 个参与方、55 个活动和 25 条消息流，以及 9 条跨参与方响应约束。该实验对每条约束分别设置完整模型和缩减模型的 PBES 工具阶段超时时间，默认上限为 180 秒。

运行命令：

```powershell
python -B scripts\benchmark_qingdao_resource_limited.py `
    --case-dir experiments\qingdao_port `
    --output-dir results\verification_real_cases `
    --timeout-seconds 180
```

结果写入：

```text
results/verification_real_cases/qingdao_port_resource_limited.json
results/verification_real_cases/qingdao_port_resource_limited.csv
results/verification_real_cases/reduced_models/qingdao_port/
```

该脚本支持断点继续。如果需要完全重新执行，应指定一个新的输出目录，例如：

```powershell
python -B scripts\benchmark_qingdao_resource_limited.py `
    --case-dir experiments\qingdao_port `
    --output-dir tmp\qingdao_resource_limited_rerun `
    --timeout-seconds 180
```

完整模型的 9 条约束需要分别调用 `lps2pbes` 和 `pbes2bool`，因此该实验可能持续较长时间。耗时主要来自 `pbes2bool` 对完整 PBES 的逐条求解，而不是 BPMN 转换或 mCRL2 线性化。缩减模型规模较小时，求解时间通常会明显下降。

## 实验产物说明

### BPMN 和流程文件

- `collaboration.bpmn`：包含多个参与方、子流程和消息流的协作模型。
- `tmp/*.bpmn`：从协作模型中拆分得到的参与方 BPMN 文件。
- `behavior.rpst`：流程树及其结构化行为表示。

### mCRL2 文件

- `*.mcrl2`：生成的 mCRL2 规范。
- `*.mcrl2proj`：mCRL2 工程描述文件。
- `*.lps`：由 `mcrl22lps` 生成的线性过程规范。
- `*.mcf`：模态 $\mu$ 演算性质。
- `*.pbes`：由 `lps2pbes` 生成的参数化布尔方程系统。
- `*.aut`：由 `lps2lts` 生成的显式状态空间或反例证据。

### JSON 和 CSV

JSON 文件保存完整的实验配置、运行记录、模型规模、时间、内存和验证结果。CSV 文件用于论文表格整理和结果复核。`reduction.json` 还记录性质相关缩减过程中保留活动的原因及保留的消息流。

## 测试

运行全部单元测试和实验产物检查：

```powershell
python -m unittest discover -s tests -v
```

测试包括：

- BPMN 命名空间和事件规范化；
- mCRL2 模型生成；
- ConDec 公式和有限迹语义；
- 性质相关缩减；
- 六档规模实验结果；
- 八个实际案例结果；
- 青岛港资源受限实验结果；
- 缩减模型审计文件完整性。

其中 `test_experiment_artifacts.py` 依赖 `results/verification_reduction/` 和 `results/verification_real_cases/` 中已经生成的正式实验结果。若重新指定实验输出目录，测试不会自动读取新目录。

## 从原始 BPMN 重新生成单个案例

直接运行 `main.py` 可以交互式选择 `experiments/` 下的案例，并重新执行 BPMN 拆分、流程树转换、mCRL2 模型生成和性质选择：

```powershell
python -B -m bpmn2mcrl2.main
```

该模式会在所选案例目录下更新以下内容：

```text
experiments/<case>/tmp/
experiments/<case>/properties/
experiments/<case>/tmp_mcrl2project/
```

批量实验建议使用 `scripts/` 下的专用脚本，因为这些脚本会固定输入、输出、重复次数和统计方式。

## 复现实验时的注意事项

1. 所有命令均应在仓库根目录执行，否则脚本中的相对路径可能无法解析。
2. mCRL2 工具必须能够从 PowerShell 的 `PATH` 中直接调用。
3. 规模化实验脚本会重新生成 `experiments/verification_scale/` 下的基准模型。
4. 性质相关缩减实验会重建输出目录下的 `reduced_models/`。
5. 长时间实验会在 `tmp/benchmark_work/` 下产生临时模型和工具输出。
6. 不同处理器、内存容量、操作系统负载和 mCRL2 版本会影响耗时与峰值内存，但验证真值和缩减前后的结果一致性应保持不变。
7. 资源受限实验中的超时表示指定工具阶段超过资源上限，不等同于业务约束不成立。
