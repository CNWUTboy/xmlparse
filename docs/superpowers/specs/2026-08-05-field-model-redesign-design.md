# 11 属性字段模型重设计 + 新示例协议

## Context

现有 `core/model.py` 的 `FieldNode` 用 `name/type/length/unit(byte|bit)/endian/desc/visible` 六个核心属性描述一个字段。用户提出一套全新的、固定 11 个属性的字段模型，用于更贴近实际协议字典的使用场景（缩放、单位显示、保留字段、隐藏字段、取值枚举等）。这是对 `FieldNode` 的**彻底替换**，不是叠加扩展；`GroupNode`、`Protocol`、`TypeDef` 保持不变并继续复用。

随此重设计一并提供一个新的示例协议配置，替换现有两个旧示例（`config.xml`/`trade_msg_demo.xml`，直接删除，不迁移），字段布局来自用户给出的实际数据结构：

- 数据头：32 位无符号整型标志位、32 位无符号整型类型标识、8 位无符号连接 id。
- 数据体：32 位无符号协议 id、16 位无符号年、4 位无符号月、8 位无符号日、8 位无符号时、8 位无符号分、8 位无符号秒、10 位无符号毫秒。

月（4 位）、毫秒（10 位）不是 8 的倍数，紧密位打包会导致整个数据体（94 位）无法整字节对齐。已与用户确认采用方案 A：月、毫秒各自独立占满一个字节对齐的整字节槽位（月用 `uint8` 占 1 字节，高 4 位不使用但不需要单独建模；毫秒用 `uint16` 占 2 字节，高 6 位同理），不引入专门的“保留位”字段类型。最终：报文头 9 字节，报文体 13 字节，总计 22 字节。

## FieldNode：11 个属性

| # | 用户提出的属性 | 内部/XML 属性名 | 类型 | 默认值 | 说明 |
|---|---|---|---|---|---|
| 1 | 字段名 | `label` | str | `""` | 纯展示用中文名，无唯一性约束，不参与解析/序列化逻辑 |
| 2 | 字段英文名 | `name` | str | 必填 | 唯一标识符：XML 属性名、`values` dict 的 key、内部引用（如 `Group.repeat="ref:xxx"`）全部用它 |
| 3 | 字段类型 | `type` | str | 必填 | 枚举值本身隐含字段长度，见下一节 |
| 4 | 缩放比例值 | `scale` | float | `1` | 解析：`显示值 = 原始整数 × scale`；序列化：`原始整数 = round(用户输入 / scale)` |
| 5 | 单位 | `unit` | str | `""` | 纯展示字符串（如 `"℃"`），可为空，不参与任何计算。（注：旧模型里 `unit` 表示“byte/bit”单位——该概念在新模型中完全内化到 `resolve_field_type` 的内部计算里，不再作为 `FieldNode` 的存储属性，因此这里复用 `unit` 这个属性名不会冲突） |
| 6 | exp | `exp` | str | `""` | 完全预留属性，解析器/序列化器不读取也不写入它的语义，仅原样存储、原样回写 XML |
| 7 | 默认值 | `default` | str | `"0"` | 用于：① `skip_parse` 字段序列化时自动填充（无需用户输入）；② `hidden` 字段在 `/serialize` 页面输入框的预填值（用户仍可编辑） |
| 8 | 不解析本字段 | `skip_parse` | bool | `False` | 解析时仍按字段宽度推进游标（保证后续字段偏移正确），但**该字段完全不出现在解析结果里**（不是“隐藏”，是“缺席”）。序列化时永远从 `default` 自动取值，不在 `values` 输入里要求/查找该字段，前端不渲染其输入框 |
| 9 | 不显示本字段 | `hidden` | bool | `False` | 解析时正常解码并写入结果，只是结果项多一个 `hidden: true` 标记；`/parse` 页面据此隐藏该行显示。序列化行为不受影响：`/serialize` 页面仍渲染输入框，预填 `default`，用户可编辑 |
| 10 | 大小端 | `endian` | int | `1` | `0`=小端，`1`=大端。`FieldNode` 上永远是一个确定的 int（缺省视为 `1`/大端），不存在“未设置”的第三态。内部换算：`"big" if field.endian else "little"`（`1`→`"big"`，`0`→`"little"`，与 Python 真值判断天然吻合） |
| 11 | 描述 | `desc` | list | `[]` | 不是自由文本，而是“取值→说明文字”的结构化枚举表，见下面单独一节 |

`extra: dict` 保留（继承自旧模型），用于承载这 11 个属性之外、用户在编辑器里自行加的任意自定义 XML 属性列，行为与旧模型一致。

`GroupNode`、`Protocol`、`TypeDef` 三个类完全不变。

## 字段类型枚举

**内置定长类型**（无需在 `<Types>` 声明，直接在 `core/types_registry.py` 里用 `register_type(..., bits=N, bit_decoder=..., bit_encoder=...)` 注册，走位级解码路径，天然支持非 8 的倍数的位宽如 `uint4`）：

- 无符号：`uint4`（4 位）、`uint8`（8 位）、`uint16`（16 位）、`uint32`（32 位）
- 有符号（二进制补码，解码时按位宽做符号扩展）：`int8`（8 位）、`int16`（16 位）、`int32`（32 位）

**变长类型**（`string`/`hex`/`bcd`）：单一枚举值无法隐含长度，字段的 `type` 引用协议 `<Types>` 区块里一个自定义 `TypeDef` 的 `name`；`TypeDef` 类结构不变（`name/base/bits/endian/desc`），`base` 填 `"string"`/`"hex"`/`"bcd"`，`bits` 填字节长度 × 8：

```xml
<Types>
  <TypeDef name="accountNo10" base="string" bits="80"/>  <!-- 10 字节 -->
</Types>
...
<Field name="accountNo" type="accountNo10" .../>
```

`resolve_field_type`（`core/stream_parser.py`）已经原生支持“字段无显式 `length` 时，用类型注册表/`TypeDef` 的默认位宽”这条路径——本次重设计不需要新建这套机制，只需往 `types_registry` 里多注册 7 个内置类型。

## `desc`：结构化取值枚举

不用分隔符字符串（如 `"1=登录;2=心跳"`），而是 `<Field>` 下嵌套子元素：

```xml
<Field name="msgType" label="消息类型" type="uint8" desc="">
  <Desc>
    <Item key="1" value="登录"/>
    <Item key="2" value="心跳"/>
    <Item key="3" value="退出"/>
  </Desc>
</Field>
```

对应 `FieldNode.desc` 是一个 list：`[{"key": "1", "value": "登录"}, {"key": "2", "value": "心跳"}, {"key": "3", "value": "退出"}]`。空列表时不输出 `<Desc>` 子元素（与 `Field` 上其它可选属性一致的省略规则）。

解析行为：解码出字段原始值后，把值转成字符串去匹配 `desc` 列表里的 `key`；匹配上则在解析结果里附带 `desc_text`（如 `"登录"`）；不匹配或 `desc` 为空则不附带（或为空字符串）。这纯粹是解析结果的展示层信息，**不影响序列化**——序列化仍然只接受原始数值输入，不接受 `desc_text` 里的文字。

## 解析/序列化行为变更总览（`core/stream_parser.py` / `core/stream_serializer.py`）

- `resolve_field_type` 的 `endian` 解析从字符串属性改为读取 `field.endian`（int）并按上文规则换算成 `"big"/"little"`；`TypeDef.endian` 默认端序回退路径在新模型字段下实质上不再被触发（因为字段级 `endian` 永远有确定值），保留代码本身不需要删除，无害。
- `_parse_field` 新增：
  - 若 `field.skip_parse`，仍计算 `bit_length` 并推进 `ctx["bitpos"]`，但不 decode、不把结果 append 进返回列表。
  - 否则正常 decode 后，若 `field.desc` 非空，查表附加 `desc_text`；结果字典新增 `hidden: field.hidden`；应用 `scale`（`scale == 1` 时保留原始整数类型不变，避免无意义的 int→float 转换；否则 `value = raw_value * scale`）。
- `_serialize_field` 新增：
  - 若 `field.skip_parse`，直接用 `field.default` 当作 `value_str` 编码，不查 `values` 参数、不因缺失报错。
  - 否则若 `field.scale != 1`，先把 `values[field.name]` 除以 `scale` 再 `round()` 成整数字符串，再走原有编码逻辑；`scale == 1` 时行为与现在完全一致。

## 新示例协议配置

新文件 `data/configs/device_status_demo.xml`（+ 对应 `.meta.json`），替换 `data/configs/config.xml`/`.meta.json` 和 `data/configs/trade_msg_demo.xml`/`.meta.json`（两者连同其 `.meta.json` 一并删除，无需数据迁移）：

```xml
<?xml version="1.0" encoding="UTF-8"?>
<Protocol name="设备状态上报" version="1.0" desc="示例：报文头 + 时间戳协议体">
  <Header>
    <Field name="flags" label="标志位" type="uint32" endian="1"/>
    <Field name="typeId" label="类型标识" type="uint32" endian="1"/>
    <Field name="connId" label="连接id" type="uint8" endian="1"/>
  </Header>
  <Body>
    <Field name="protoId" label="协议id" type="uint32" endian="1"/>
    <Field name="year" label="年" type="uint16" endian="1"/>
    <Field name="month" label="月" type="uint8" endian="1"/>
    <Field name="day" label="日" type="uint8" endian="1"/>
    <Field name="hour" label="时" type="uint8" endian="1"/>
    <Field name="minute" label="分" type="uint8" endian="1"/>
    <Field name="second" label="秒" type="uint8" endian="1"/>
    <Field name="ms" label="毫秒" type="uint16" endian="1"/>
  </Body>
</Protocol>
```

Slug: `device_status_demo`。9 字节头 + 13 字节体 = 22 字节。所有字段都不设置 `scale`/`unit`/`exp`/`skip_parse`/`hidden`/`desc`（用默认值），因为示例的重点是展示新字段类型枚举与字节对齐布局。`scale`/`skip_parse`/`hidden`/`desc` 这些可选属性的行为覆盖，放在 `core/model.py`/`stream_parser.py`/`stream_serializer.py` 的单元测试里用独立构造的 `FieldNode` 验证，不要求塞进这个示例协议本身。

## 前端影响范围（详细任务留给实现计划）

- `templates/parse.html` / 对应 JS：结果表格需要新增/调整列（`label` 展示、`desc_text`、按 `hidden` 过滤行）。
- `templates/serialize.html` / `static/js/serialize.js`：字段表格需要新增列（`label`、`unit`、`default` 预填），`skip_parse` 字段不渲染输入行。
- 编辑器相关页面（若存在）对新 11 属性字段的增删改渲染，同样在实现计划里逐一列出。

## 测试范围（详细用例留给实现计划）

- `core/model.py`：新 `FieldNode` 的 XML↔字典↔XML 往返一致性，含 `<Desc><Item>` 子元素往返、`extra` 保留、`endian`/`skip_parse`/`hidden` 的 0/1 ↔ bool 转换。
- `core/types_registry.py`：新注册的 7 个内置类型（`uint4/8/16/32`、`int8/16/32`）的位级编解码正确性，含边界值和符号扩展。
- `core/stream_parser.py`：`skip_parse` 字段游标推进但结果缺席、`hidden` 字段结果里带标记、`desc` 命中/不命中、`scale != 1` 的换算。
- `core/stream_serializer.py`：`skip_parse` 字段自动用 `default` 填充、`scale != 1` 的反向换算与四舍五入、`endian` int→string 换算在字节序列化里生效。
- 端到端：用新的 `device_status_demo.xml` 走一遍序列化→解析往返，核对 22 字节且字段值一致。

## 范围之外（YAGNI）

- 不引入专门的“保留/填充位”字段类型——本次示例协议的对齐问题用“把奇数位宽字段扩成整字节”解决，不需要保留位建模。
- 不改动 `GroupNode`/`Protocol`/`TypeDef` 的既有行为。
- 不做旧协议配置到新模型的自动迁移工具——两个旧示例直接删除。
- `desc` 枚举匹配只做精确字符串匹配，不做范围匹配（如 `1-10=xxx`）。
