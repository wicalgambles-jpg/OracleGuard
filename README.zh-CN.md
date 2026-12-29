# OracleGuard

[English](README.md) · [下载版本](https://github.com/wicalgambles-jpg/OracleGuard/releases/latest) · [契约说明](docs/contracts.md) · [自动测试](https://github.com/wicalgambles-jpg/OracleGuard/actions/workflows/tests.yml)

**找出会误拒合法答案的 Python 断言。** 给出结果必须满足的规则和待检查的断言，OracleGuard 会在本地寻找具体反例。适用于人工编写或 AI 生成的测试。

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

离线安装可从发行页下载 wheel，运行 `python -m pip install --no-index oracleguard_tests-0.1.0-py3-none-any.whl`。

## 看懂报告

`OG001` 表示合法输出被拒绝。`OG002` 表示断言接受了你提供的非法样例。工具会先检查这些样例确实违反契约。例如，把列表转成集合再比较，可能漏掉重复次数错误。

下图的测试只允许两种完整排列。前两项从第一种取，后两项从第二种取，拼在一起仍满足分区要求，测试却拒绝了它。逐个位置看，每个值都曾在相同位置通过。色块和编号标明了来源。

<img src="docs/report.png" width="680" alt="合法分区 [2, 1, 7, 8] 被拒。前两项来自通过例 1，后两项来自通过例 2。">

用 `oracleguard check examples/contracts.json --format html -o blocks.html` 可以复现这份报告。输出文件须使用新文件名。

## 支持的契约

| 类型 | 含义 |
|---|---|
| `permutation` | 元素与出现次数相同，允许任意重排 |
| `partition` | 小于分界值的元素在前，其余在后，两段内部任意重排 |
| `topological` | 每个节点恰好一次，满足所有有向依赖 |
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

默认每例检查至多 1,000 个合法输出。可用 `--limit` 调整，上限 10,000。未查完也没有反例时会报告未知。明确要求保持精确输出的测试用 `"intent":"snapshot"` 标记跳过。

“通过”只覆盖给出的合法域和非法样例。工具无法猜测未写出的需求，也不能判定断言是如何生成的。报告包含表达式及部分输入值，分享前请检查内容。

[开发和复核](CONTRIBUTING.md) · [更新记录](CHANGELOG.md) · [MIT 许可证](LICENSE)
