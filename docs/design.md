# 协议字段字典工具 — 设计说明

## 1. 概述

这是一个内部使用的协议字段字典编辑与二进制流解析工具：用户在网页编辑器中以
"字段字典"的形式描述一个通信协议（报文头/报文体、字段名、类型、长度、字节序等），
工具将其保存/导出为标准化的 XML，并可用同一份协议定义去解析一段实际的十六进制/
二进制字节流，逐字段展示解析结果，用于协议联调、报文分析等场景。

技术栈：后端 Flask（无数据库，配置以 XML+JSON 文件落盘），前端原生 JavaScript
（无框架），Bootstrap 做样式。

## 2. 总体架构

```
浏览器 (static/js/*.js + templates/*.html)
   │  fetch() 调用 REST API（JSON / multipart）
   ▼
app.py（Flask 路由 + 请求校验）
   │
   ├── core/model.py         协议数据模型：XML ↔ 内部对象树 ↔ dict(JSON)
   ├── core/stream_parser.py 按协议定义解析字节流
   ├── core/types_registry.py 字段"类型"到解码函数的注册表
   ├── core/custom_types.py  面向开发者的自定义类型扩展点（示例）
   └── core/storage.py       协议配置的文件系统存取（data/configs/*.xml + *.meta.json）
```

设计上刻意不引入数据库和前端框架：这是单机/小团队内部工具，数据量小，
文件系统 + 原生 JS 足够，且便于直接阅读/版本管理导出的 XML。

## 3. 数据模型（`core/model.py`）

协议在内存中是一棵树：`Protocol` 包含 `header`（报文头字段列表）、`body`（报文体
字段列表）和 `types`（协议级自定义类型定义列表）。`header`/`body` 中的每个节点是：

- **`FieldNode`**：一个具体字段。核心属性：
  - `name`：字段名，解析结果与 `Group.repeat="ref:xxx"` 均按此名引用。
  - `type`：类型名，对应 `types_registry` 里注册的解码器，或 `Protocol.types`
    中定义的协议级自定义类型名。
  - `length`：长度数值，单位由 `unit` 决定；**允许省略（缺省为 0）**——
    此时长度改由 `type` 隐含的默认位宽提供（见第 5 节），真正"长度是否可解析"的
    校验推迟到解析字节流时进行，风格上与现有 `endian`/BCD 校验一致。
  - `unit`：`"byte"`（默认，兼容历史配置）或 `"bit"`，决定 `length` 的含义。
  - `endian`：`"big"` / `"little"` / 空（表示"未指定，由类型/默认值决定"）。
  - `desc`：说明文字。
  - `extra`：dict，任意自定义扩展属性（例如 `string` 类型的 `encoding`），
    对应 XML 元素上除核心属性外的其余属性，编辑器里"添加自定义列"就是往这里加键。

- **`GroupNode`**：可重复的字段分组，`repeat` 可以是整数字符串（固定次数）
  或 `"ref:字段名"`（运行时从已解析字段的值里取重复次数），`children` 可以
  任意嵌套 `FieldNode`/`GroupNode`。

- **`TypeDef`**：协议级自定义类型定义（新增），见第 5 节。

`Protocol`/`FieldNode`/`GroupNode`/`TypeDef` 都实现同一套四个方法，保证三种表示
（XML、内部对象、dict/JSON）互相无损转换：

| 方法 | 用途 |
|---|---|
| `to_dict` / `from_dict` | 前端 JSON 交互（编辑器状态 ↔ 后端） |
| `to_xml_element` / `from_xml_element` | 落盘导出/导入的 XML |

`Protocol.to_xml_bytes/from_xml_bytes` 是顶层入口，`<Types>` 子元素仅在
`self.types` 非空时才生成，保证旧协议 XML（没有该区块）解析结果与之前完全一致。

## 4. 二进制流解析引擎（`core/stream_parser.py`）

`parse_stream(protocol, data)` 是唯一入口，返回：

```json
{
  "header": [ ...字段/分组解析结果... ],
  "body":   [ ...字段/分组解析结果... ],
  "consumed": 4,       // 已消耗字节数（向上取整）
  "consumed_bits": 32, // 已消耗位数（精确值）
  "total": 4           // 输入字节流总长度
}
```

### 4.1 位级解析：核心是把"位置"从字节改成比特

历史实现里游标 `ctx["pos"]` 是字节位置，字段直接 `data[start:start+length]` 切片。
为了支持"4 位标志位""12 位跨字节字段"这类非字节对齐长度，游标改成
`ctx["bitpos"]`（比特位置），全程以比特为单位推进；字节字段等价于
`length * 8` 位，因此位字段和字节字段可以在同一个 header/body 里任意混排、
无缝衔接，不需要为两种字段分别维护游标。

**位编号约定**（写在模块 docstring 里，属于需要显式说明的隐藏约定）：

> 位在字节流里的排列顺序固定是"每字节内 MSB 先、跨字节按流顺序"，与 `endian`
> 无关；`endian` 只决定一个位字段横跨的字节窗口在换算成整数前要不要整体反转。

核心函数 `_read_bits(data, bit_offset, bit_length, endian, field_name)`：

```python
byte_start = bit_offset // 8
lead = bit_offset - byte_start * 8            # 该比特位置在起始字节内的前导位数
num_bytes = (lead + bit_length + 7) // 8       # 需要跨越的字节数
window = data[byte_start : byte_start+num_bytes]
if endian == "little":
    window = window[::-1]                      # 大小端只影响窗口整体的字节顺序
num = int.from_bytes(window, "big")
shift = num_bytes*8 - lead - bit_length
value = (num >> shift) & ((1 << bit_length) - 1)
```

这个算法有一个关键性质，也是零回归的保证：**当字段字节对齐、且位长是 8 的整数倍时，
其结果与 `int.from_bytes(raw, endian)` 完全等价**（`test_byte_field_
equivalent_to_int_from_bytes_both_endians` 用例直接断言了这一点）。因此纯字节字段
（历史上所有已有配置）的解析行为不受任何影响。

`_parse_field` 按 `unit` 分两条路径：

- `unit == "byte"`：要求当前 `bitpos` 必须是 8 的倍数（否则说明前面某个位字段没有
  填满整字节就跟了一个字节字段，是配置错误，直接抛 `StreamParseError` 提示用户），
  其余逻辑不变，走 `types_registry.decode(raw_bytes, field)`。
- `unit == "bit"`：走 `_read_bits` 拿到整数，再交给 `types_registry.decode_bits`
  按类型转成最终值。

字段解析结果里新增 `unit`、`bit_offset`、`bit_length`，同时保留 `offset`（=
`bit_offset // 8`，向下取整字节，供前端展示"大致在第几字节"）和 `length`
（按字段自身配置的单位换算回的数值），字段名不变，不破坏历史返回结构。

### 4.2 字段类型/长度/字节序的解析优先级：`_resolve_field_type`

一个字段最终用什么"底层解码器 + 位长 + 字节序"来解析，按下面优先级确定
（对应用户"既能在代码里定义类型的位数，也能直接在协议配置里定义"的诉求）：

1. **字段自身显式给的 `length > 0`**：直接用字段自己的 `length`/`unit`/`endian`。
2. 否则查 **协议级 `Protocol.types`**（按 `field.type` 名字查 `TypeDef`）：
   取其 `bits` 作为默认位长，`base` 换成实际解码器名，`endian`（若有）作为默认字节序。
3. 否则查 **代码级 `types_registry.get_type_bits(field.type)`**
   （即 `register_type(name, bits=N)` 注册时声明的默认位宽）。
4. 以上都没有 → 抛 `StreamParseError`（字段长度未知，必须在字段/类型/代码三处
   之一给出）。

字节序同理，优先级为：字段自身 `endian` > 类型默认 `endian` > `"big"`。

这样，一个协议要用"4 位类型码"，既可以在编辑器里给字段直接填
`type=uint4, unit=bit, length=4`，也可以只在 `Types` 表里定义一次
`uint4(base=int, bits=4)`，之后所有字段填 `type=uint4` 就自动是 4 位、不用重复
填 length/unit，减少重复配置和出错概率。

## 5. 类型系统（`core/types_registry.py` + `core/custom_types.py`）

类型注册表把"类型名"映射到一个解码函数，`register_type` 是唯一的注册入口：

```python
def register_type(name, bits=None, bit_decoder=None):
    ...
```

- `bits`：该类型隐含的默认位宽（供 `_resolve_field_type` 兜底使用），纯粹是
  "字段没填 length 时用什么"的默认值，字段仍可用自己的 length/unit 覆盖。
- `bit_decoder(value_int, bit_length, field)`：当该类型被当作位级字段解析时用
  的专门解码器。不提供的话，`decode_bits` 会在 `bit_length` 是 8 的倍数时退化
  为"转成 bytes 再走原有的字节解码器"（保证任何已有的字节类自定义类型，如
  `xor_checksum`，只要凑够整字节，直接可以当位字段用，不用改代码）。

`decode_bits(type_name, value_int, bit_length, field)` 是位级解码的统一入口，
处理顺序：

1. 若注册了专用 `bit_decoder`，优先用它（覆盖内置类型也可以，比如给 `int`
   注册自定义位解码）。
2. 内置 `int`/`hex`/`bcd` 直接按位长做对应格式化（`hex` 按 `ceil(bits/4)` 位
   十六进制位宽，`bcd` 要求位长是 4 的倍数，逐半字节转十进制数字，非法半字节仍
   抛 `TypeDecodeError`，和字节版 `_decode_bcd` 校验风格一致）。
3. 其余类型：位长是 8 的倍数则退化为字节解码器；否则抛
   `TypeDecodeError`（明确告诉用户"该类型不支持非字节对齐"，而不是静默给出
   错误结果）。

内置类型：`int`（大小端无符号整数）、`string`（可自定义 `encoding`，去除尾部
`\x00`）、`bcd`、`hex`。`core/custom_types.py` 是"面向开发者、不改动核心代码"的
扩展点示例文件，其中 `nibble_flags` 就是一个完整的"代码级自定义位宽类型"范例：

```python
def _nibble_flags_bit_decoder(value_int, bit_length, field):
    return [bool(value_int & (1 << i)) for i in range(bit_length)]

@register_type("nibble_flags", bits=4, bit_decoder=_nibble_flags_bit_decoder)
def _decode_nibble_flags(raw, field):
    return [bool(raw[0] & (1 << i)) for i in range(4)]
```

新增类型只需要在这个文件（或 `app.py` 里 import 的其它模块）里加一个
`@register_type` 函数，`app.py` 顶部 `import core.custom_types` 会在启动时
自动完成注册，`/api/types` 接口和编辑器的类型下拉框会自动包含它。

## 6. 协议级自定义类型：`TypeDef` / `<Types>`

不改代码、只改协议配置就能定义"位宽类型"的机制。`Protocol.types` 是
`TypeDef` 列表，每个 `TypeDef` 有 `name`（字段引用的类型名）、`base`（底层用哪个
已注册解码器，如 `int`/`hex`/`bcd`）、`bits`（默认位宽，可选）、`endian`
（默认字节序，可选）、`desc`。XML 落盘为协议根元素下的 `<Types>` 区块，位于
`<Header>`/`<Body>` 之前：

```xml
<Protocol name="demo">
  <Types>
    <TypeDef name="uint4" base="int" bits="4" desc="4位无符号"/>
    <TypeDef name="u16le" base="int" bits="16" endian="little"/>
  </Types>
  <Header>...</Header>
  <Body>...</Body>
</Protocol>
```

`name`/`base` 必填（缺失在 `from_dict`/`from_xml_element` 阶段就抛
`ModelError`，尽早失败），`bits`/`endian`/`desc` 可选。

## 7. Web API（`app.py`）

无鉴权、无会话状态的纯 REST 接口，配置持久化状态全部委托给 `core/storage.py`：

| 方法 & 路径 | 作用 |
|---|---|
| `GET /api/types` | 列出当前已注册的所有类型名（`types_registry.list_types()`） |
| `GET /api/configs` | 列出已保存协议配置的元信息（name/desc/slug/时间戳） |
| `POST /api/configs` | 保存/更新一个协议（`slug` 为空则新建并按名称生成 slug） |
| `GET /api/configs/<slug>` | 取回某个已保存协议的 dict 表示 |
| `DELETE /api/configs/<slug>` | 删除某个已保存协议 |
| `GET /api/configs/<slug>/export` | 导出某个已保存协议为 XML 附件下载 |
| `POST /api/parse-xml` | 上传一个 XML 文件，解析成 dict 返回（导入已有协议） |
| `POST /api/export` | 将编辑器里未保存的协议 dict 直接导出为 XML（不落盘） |
| `POST /api/parse-stream` | 核心解析接口：给定协议（`slug` 或内联 `protocol` JSON）+ 字节流（`file` 或 `hex` 文本），返回逐字段解析结果 |

所有接口对 `ModelError`/`StorageError`/`StreamParseError` 统一转换成
`{"error": "..."}` + 4xx 响应，不会把 Python 异常堆栈暴露给前端。

## 8. 配置持久化（`core/storage.py`）

无数据库，每个协议配置落盘为一对文件：`data/configs/<slug>.xml`（协议本体）+
`data/configs/<slug>.meta.json`（`name`/`desc`/`created_at`/`updated_at`）。
`slug` 由协议名 `_slugify` 而来，如已存在则追加 `-2`/`-3`… 保证唯一。这种设计
选择的前提是"单机/小团队内部工具、配置数量少"——不需要为此引入数据库依赖，
且 XML 文件本身可读、可用 git 之类的工具单独做版本管理。

## 9. 前端（`static/js/*.js` + `templates/*.html`）

无框架，状态是一个全局 `state` 对象 + 手写 DOM 渲染，改动后手动调用
`rerender()`：

- **`tree_table.js`**：可复用的"字段/分组"树形可编辑表格渲染器，供
  `editor.js` 的 Header/Body 两个区域共用。每行字段现在多一列"单位"
  （字节/位下拉框，默认字节），`cleanNode()` 序列化时带上 `unit`。
- **`editor.js`**：编辑器页面主逻辑。新增一块"自定义类型 (Types)"表格
  （`renderTypesTable`），可增删每个 `TypeDef` 的 name/base/bits/endian/desc；
  `fieldTypeOptions()` 把这些自定义类型名并入字段类型下拉框选项（与内置类型
  `TYPE_OPTIONS` 去重合并），使得刚定义的协议级类型可以立刻在字段的"类型"列
  里选中。`buildProtocolDict`/`applyProtocolDict` 负责 `state.types` 与
  后端 dict 的双向同步。
- **`parse.js`**：解析结果展示页面。结果表格用"位偏移"替代原来的字节偏移，
  `formatLength()` 按字段的 `unit` 分别显示"N 位"或"N 字节"，避免用户把
  位级字段的字节偏移误当成精确位置。

## 10. 测试（`tests/`）

按模块划分，共 55 个用例（`python3 -m pytest tests/ -q`）：

- `test_model.py`：XML/dict 往返、`unit`/`TypeDef` 的校验与序列化、必填字段缺失
  报错。
- `test_types_registry.py`：字节级 `decode`（int/string/bcd/hex 及非法输入）、
  位级 `decode_bits`（内置类型、位数非法、注册的 `bit_decoder`、字节倍数退化）。
- `test_stream_parser.py`：历史纯字节解析回归（含分组固定/引用重复次数）、
  位字段拆分与跨字节大小端、位字段与字节字段混排、字节字段未对齐边界报错、
  三种长度来源（字段自身/协议级 TypeDef/代码级注册）及其字节序优先级。
- `test_storage.py`：配置的增删改查与 slug 去重、元信息读写。

其中 `test_byte_field_equivalent_to_int_from_bytes_both_endians` 是位级重构
"零回归"的关键证据：直接断言新的位级引擎在字节对齐场景下与 Python 内置
`int.from_bytes` 结果一致。
