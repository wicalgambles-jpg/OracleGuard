# OracleGuard

[English](README.md) · [下载版本](https://github.com/wicalgambles-jpg/OracleGuard/releases/latest) · [契约说明](docs/contracts.md) · [自动测试](https://github.com/wicalgambles-jpg/OracleGuard/actions/workflows/tests.yml)

**在本地审查 Python 代码改动。** OracleGuard 能根据仓库内的定义检查调用参数，也能用受支持的契约检查测试断言。即使调用文件一行未改，也能追到受影响的位置。分析过程不导入项目，不安装项目依赖，不调用模型。

## 比较一次改动

下载 [oracleguard.pyz](https://github.com/wicalgambles-jpg/OracleGuard/releases/latest/download/oracleguard.pyz)，放在仓库外，用 Python 3.11 或更高版本从仓库根目录运行。

```sh
git archive --format=zip --output=../before.zip HEAD
python -I ../oracleguard.pyz review . --base ../before.zip
```

命令把工作目录和最近一次提交进行比较，也会读取符合条件、尚未加入 Git 的 Python 文件。比较已提交的改动时，把 `HEAD` 换成更早的提交。两份目录或两份本地 ZIP 也能直接比较。去掉 `--base` 可检查单份源码。

在 OracleGuard 仓库中试试[示例变更](examples/review/README.md)，假设程序放在仓库根目录。

```sh
python -I oracleguard.pyz review examples/review/after --base examples/review/before --format html -o review.html
```

打开 `review.html`。示例预期返回 1，有三条需要复核的发现和一条条件式提示。

| 位置 | 需要核实的问题 |
|---|---|
| `desk.py:5` | `price(3, 4)` 的第二个参数从单价变成附加费。调用仍能绑定，含义却变了。 |
| `desk.py:6` | `label("book")` 仍只传一个参数，新定义还需要 `lane`。 |
| `checks.py:7` | 发货前新增了封装步骤，旧断言会拒绝新的合法顺序。 |
| `checks.py:11` | 测试要求目录以固定次序列出文件。工具只检查断言，不读取实际目录内容。 |

## 在拉取请求中自动检查

把[工作流示例](examples/oracleguard.yml)保存为 `.github/workflows/oracleguard.yml`。它调用[仓库自带的 Action](action.yml)，只需要代码读取权限，无需模型密钥、测试环境或自定义规则文件。

```yaml
name: OracleGuard
on: pull_request
permissions:
  contents: read
jobs:
  review:
    runs-on: ubuntu-latest
    timeout-minutes: 6
    steps:
      - uses: wicalgambles-jpg/OracleGuard@v1.0.0
```

Action 比较 PR 基线与预合并结果。默认只因新增的复核项返回 1，已有问题和条件式提示不阻断。输入或分析不完整返回 2，`--fail-on none` 也会保留这个状态。若要求至少核对一个测试契约，请加 `--require contracts`。

**先看覆盖范围。** 六组公开版本变更共比较 2,508 个签名。新版快照中 4,028 处断言没有一处命中测试契约或目录顺序检查。另两次真实改动中，工具在未修改的文件里定位了 17 个新出现的不兼容调用。可查看[验证范围和漏报](docs/validation.md)及[命令、Python 接口和报告说明](docs/review.md)。

## 直接扫描现有测试

用同一份程序扫描测试目录。

```sh
python -I oracleguard.pyz scan tests/
python -I oracleguard.pyz scan tests/ --explain --format json -o review.json
```

试试 `scan examples/discovery.py`。即使没有安装 igraph，也能看到[这个断言](examples/discovery.py)会拒绝的另一种合法顺序。报告区分已匹配和已跳过的位置。发现反例返回 1，零匹配返回 2。返回 0 只代表匹配范围内通过。

内置规则覆盖 graphlib、SymPy、Dask、more-itertools、igraph、rustworkx、NetworkX 的部分调用。在[六个项目的七个固定文件](docs/field.md)中，新版默认匹配 940 处断言中的 34 处。比 0.2 多出的 14 处来自 0.3 内置的两条规则。用于 CI 前，请检查剩余 906 处跳过的原因和[适用范围](docs/scan.md)。

## 追踪经过辅助函数的结果

在仓库根目录用下载的单文件程序扫描示例。两个示例都无需安装被测库。

```sh
python -I oracleguard.pyz scan examples/helpers.py
python -I oracleguard.pyz scan examples/validator.py --format html -o order.html
```

[第一个示例](examples/helpers.py)中，`keys_for` 调用 `shuffle` 后把结果转成集合。报告会标出两个函数的位置，给出能通过断言却多出一个元素的反例，退出码为 1。[第二个示例](examples/validator.py)中，两条断言共同检查一个排序结果。打开 `order.html` 可以看到每个非法样例在哪一行被拦下，退出码为 0。

`scan` 可以追踪单个文件中的辅助函数。`review` 还能沿受支持的导入跨文件追踪。可以用 `--no-flow` 关闭。[NetworkX 实例和复核方法](docs/flow.md)展示了三条断言如何联合判定。

## 给自己的函数配置一次规则

在 [team-rules.json](examples/team-rules.json) 中写明参数位置，便能同时检查 [team.py](examples/team.py) 里的两个调用。CI 可用 `--min-sites 2` 在匹配位置少于两个时返回 2。建议按仓库实际情况设置阈值。

```sh
python -I oracleguard.pyz scan examples/team.py --rules examples/team-rules.json
```

## 显式指定契约

例如，构建和代码检查都要先于发布完成，但两者谁先执行并无限制。下面的断言固定了整个顺序。

```python
# oracleguard: {"kind":"topological","nodes":["build","lint","ship"],"edges":[["build","ship"],["lint","ship"]]}
assert result == ["build", "lint", "ship"]
```

结果 `["lint", "build", "ship"]` 同样合法，却会触发这条断言。应检查任务是否完整、两条依赖是否成立，保留独立任务交换次序的自由。对照 [原测试](examples/pipeline.py) 和 [修正示例](examples/fixed.py)。

## 快速试用

需要 Python 3.11 或更高版本。下载单文件 [oracleguard.pyz](https://github.com/wicalgambles-jpg/OracleGuard/releases/latest/download/oracleguard.pyz)，无需安装第三方运行库、注册或调用模型。

```sh
python oracleguard.pyz demo
python oracleguard.pyz demo --format html -o report.html
```

直接在浏览器打开 `report.html`。将上方示例另存为 `schedule.py`，运行 `python oracleguard.pyz check schedule.py`，预期退出码为 1，表示找到了问题。

也可以在克隆仓库后使用虚拟环境安装命令行工具。

```sh
python -m pip install .
oracleguard check examples/fixed.py
oracleguard check examples/contracts.json --format json
```

离线安装可从发行页下载 wheel，运行 `python -m pip install --no-index oracleguard_tests-1.0.0-py3-none-any.whl`。

## 看懂报告

`OG001` 表示合法输出被拒绝。`OG002` 表示断言接受了非法样例。`scan` 默认生成部分非法样例，可用 `--no-probes` 关闭。`check` 支持手动提供样例或加 `--probe` 自动生成。例如，把列表转成集合再比较，可能漏掉重复次数错误。修复建议会用当前输入复核，不会自动修改代码。

下图的测试只允许两种完整排列。前两项从第一种取，后两项从第二种取，拼在一起仍满足分区要求，测试却拒绝了它。逐个位置看，每个值都曾在相同位置通过。色块和编号标明了来源。

<img src="docs/report.png" width="680" alt="合法分区 [2, 1, 7, 8] 被拒。前两项来自通过例 1，后两项来自通过例 2。">

用 `oracleguard check examples/contracts.json --format html -o blocks.html` 可以复现这份报告。输出文件须使用新文件名。

## 支持的契约

| 类型 | 含义 |
|---|---|
| `permutation` | 元素与出现次数相同，允许任意重排 |
| `partition` | 小于分界值的元素在前，其余在后，两段内部任意重排 |
| `topological` | 每个节点恰好一次，满足所有有向依赖 |
| `sequence_property` | 判断元素是否全相等、互异、回文或非降序 |
| `shortest_path` | 无权有向图中边数最少的任意路径 |
| `choices` | 用户给定的合法备选。默认不认为已经列全 |

在 Python 文件中，将单行 JSON 标记放在 `assert` 正上方并保持相同缩进。默认变量名为 `result`，可在标记内指定 `"variable":"steps"`。也可以按 [JSON 示例](examples/contracts.json) 单独提供数据。工具只解析标记的断言，支持字面量、比较、逻辑、切片、`len`、`sorted`、`set`、`index` 和 `count` 等，不导入测试文件，也不执行其中的函数。

## 在 Python 中使用

```python
from oracleguard import audit

report = audit(
    {
        "name": "重复次数",
        "contract": {"kind": "permutation", "items": ["A", "A", "B"]},
        "assertion": "set(result) == {'A', 'B'}",
        "invalid": [["A", "B", "B"]],
    }
)
assert report["findings"] == ["OG002"]
```

## 自动化与限制

`check` 的退出码为 0 表示至少有一个实际检查的案例，且所有已检查案例都通过。1 表示存在具体反例且没有未知案例。2 表示输入有误、存在未知案例或所有案例都是主动跳过的快照。即使搜索没有完成，已经找到的反例仍然保留。

默认每例检查至多 1,000 个合法输出。可用 `--limit` 调整，上限 10,000。若能证明所有排列上的表达式相同，工具只检查一个代表并输出证明依据。未查完、没有证明也没有反例时会报告未知。明确要求保持精确输出的测试用 `"intent":"snapshot"` 标记跳过。

“通过”只覆盖给出的合法域和非法样例。工具无法猜测未写出的需求，也不能判定断言是如何生成的。报告包含表达式及部分输入值，分享前请检查内容。

[开发和复核](CONTRIBUTING.md) · [更新记录](CHANGELOG.md) · [MIT 许可证](LICENSE)
