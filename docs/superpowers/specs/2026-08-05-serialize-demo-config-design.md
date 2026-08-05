# 示例配置 + 字节流序列化功能 设计文档

日期：2026-08-05

## 背景

现有工具支持：XML 配置的解析/编辑（Header/Body 树形展示、增删行列）、按配置把真实字节流解析成结构化字段值。本次新增两项：

1. 一份新的示例配置：Header 4 个字段共 2 字节，Body 9 个字段共 12 字节，覆盖已支持的多种类型和位级/字节级混合场景。
2. 序列化功能：按字段逐个赋值，依据 XML 配置生成对应的十六进制字节流——即解析功能的逆操作。

## 1. 新增示例配置

新建 `data/configs/trade_msg_demo.xml`（slug=`trade_msg_demo`），不覆盖现有 `config.xml`。

**Header（4 × 4bit = 16bit = 2 字节）**

| 字段 | 类型 | 长度 | 说明 |
|---|---|---|---|
| msgType | int | 4bit | 消息类型 |
| version | int | 4bit | 协议版本 |
| flags | hex | 4bit | 标志位(HEX) |
| seq | int | 4bit | 序号 |

**Body（9 字段 = 96bit = 12 字节）**

| 字段 | 类型 | 长度 | 说明 |
|---|---|---|---|
| accountNo | string | 4 字节 | 账号 |
| txnType | int | 1 字节 | 交易类型 |
| currency | hex | 1 字节 | 币种代码 |
| amount | bcd | 3 字节 | 交易金额（6 位 BCD） |
| statusFlag | int | 1bit | 状态标志位 |
| retryFlag | int | 1bit | 重试标志位 |
| priority | int | 2bit | 优先级 |
| reserved | int | 4bit | 保留位（`visible=false`） |
| checksum | hex | 2 字节 | 校验和 |

字段顺序满足字节对齐：Header 16bit 后字节对齐；Body 前 4 个字节级字段（32+8+8+24=72bit）后仍字节对齐；4 个位级字段合计 8bit，凑满 1 字节后再接字节级的 `checksum`。总计 Header 2 字节 + Body 12 字节 = 14 字节。

## 2. 序列化引擎

### 架构

新增 `core/stream_serializer.py`，与 `core/stream_parser.py` 对称，复用同一套位打包规则（MSB-first 位编号，`endian` 只影响位窗口的字节序，不影响位编号）。

- `stream_parser.py` 中的 `_resolve_field_type()` 更名为公开的 `resolve_field_type()`（原逻辑不变），两个模块共用，避免重复实现字段位宽/端序解析规则。
- `core/types_registry.py`：
  - `register_type()` 新增可选参数 `encoder`（字节级编码函数）、`bit_encoder`（位级编码函数），与现有 `bit_decoder` 对称。
  - 新增顶层函数 `encode(type_name, value_str, byte_length, field) -> bytes` 和 `encode_bits(type_name, value_str, bit_length, field) -> int`，分别是 `decode()`/`decode_bits()` 的逆操作。`encode_bits` 在类型未注册专属 `bit_encoder` 且位宽是 8 的倍数时，回退为调用字节级 `encode()` 再转 int（镜像 `decode_bits` 现有回退逻辑）。
  - 为内置类型注册 encoder：
    - `int`：解析十进制或 `0x` 前缀十六进制文本；按位宽/字节宽做无符号范围校验；越界报错。
    - `hex`：校验十六进制字符数（去空格后）与字段位宽/字节宽精确匹配；非法十六进制字符报错。
    - `bcd`：校验数字个数与字段位宽/字节宽精确匹配（每 4bit/每字节 2 位数字）；非数字字符报错。
    - `string`：按 `field.extra.encoding`（默认 utf-8）编码；超过字段字节长度报错；不足时右侧补 `\x00`（与解码时 `rstrip('\x00')` 对称）。
  - 自定义类型（`xor_checksum`、`nibble_flags`，定义于 `core/custom_types.py`）本次不注册 encoder；若配置引用了这些类型做序列化，`encode()`/`encode_bits()` 会明确抛出「类型 %r 未注册序列化(encoder)」，而不是静默失败或猜测编码方式。

- `core/stream_serializer.py`：
  - `class StreamSerializeError(ValueError)`。
  - `serialize_stream(protocol, values)`：
    - `values` 是扁平字典 `{字段名: 字符串取值}`，键为 Header/Body 中所有 `Field` 的 `name`（要求在协议内唯一，与现有 `ctx["values"]` 解析逻辑的隐含假设一致）。
    - 按 Header→Body 顺序遍历顶层节点；若遇到 `GroupNode`，直接抛出 `StreamSerializeError("暂不支持分组(Group)序列化: <组名>")`（本次不支持分组，YAGNI，与现有 `parse_stream` 对分组的完整支持不对称，属已知范围限制）。
    - 每个 `FieldNode`：用 `resolve_field_type()` 得到 `(base_type, bit_length, unit, endian)`；从 `values` 取值（缺失则报「缺少字段 %s 的取值」）；
      - `unit == "byte"`：校验当前位偏移字节对齐（同 `parse_stream` 的对齐校验），调用 `types_registry.encode()` 得到 `bytes`，直接写入/扩展输出 `bytearray` 对应区间。
      - `unit == "bit"`：调用 `types_registry.encode_bits()` 得到整数值，调用新增的 `_write_bits()` 写入。
    - `_write_bits(buffer, bit_offset, bit_length, value_int, endian, field_name)`：`_read_bits()` 的逆操作——按 `endian` 读回窗口当前内容（不足字节自动补零扩展 buffer）、与待写入的值做 OR 合并、按 `endian` 决定是否整体反转字节序后写回 buffer，保证同一字节内多个位字段依次打包不互相覆盖。
    - 返回 `{"hex": "<大写十六进制字符串，不含分隔符>", "length": <字节数>}`。
  - 类型编码报错（`TypeDecodeError`）统一转换为 `StreamSerializeError("字段 %s 序列化失败: %s" % (字段名, 原始错误))`，与 `parse_stream` 现有错误包装方式一致。

### 接口

`POST /api/serialize-stream`

- 入参（JSON）：`{"slug": "...", "protocol": {...}, "values": {"字段名": "取值文本", ...}}`（`slug` 和 `protocol` 二选一，逻辑同现有 `/api/parse-stream`）。
- 出参：`{"hex": "1A2B3C...", "length": 14}`。
- 出错：400 + `{"error": "..."}`，错误信息精确到字段名（如「字段 amount 需要 6 位 BCD 数字，实际为 'ab12'」）。

### 前端

- 新增路由 `/serialize` → `templates/serialize.html`，导航栏新增「序列化」入口（`templates/base.html`）。
- 页面：选择协议配置（复用 `/api/configs` 下拉逻辑）→ 加载配置后，按 Header/Body 各渲染一张表格：只读列（名称/类型/长度/说明）+ 一列取值 `<input>`；若协议顶层含 `Group` 节点，整页提示「该协议包含分组，暂不支持序列化」并禁用生成按钮。
- 点击「生成十六进制流」：收集所有 `<input>` 值为 `{字段名: 取值}`，`POST /api/serialize-stream`，展示结果（十六进制按字节加空格分隔、总字节数），并提供「下载为二进制文件」按钮（复用现有 `downloadBlobResponse` 风格）。
- 新增 `static/js/serialize.js`。

## 错误处理

- 所有面向用户的报错都精确到字段名，格式与现有 `parse_stream`/`ExcelImportError` 保持一致（中文，含具体数值/期望值）。
- 后端对 `values` 中未出现在协议里的多余键不做校验，直接忽略（宽松策略，与现有 Excel 导入对未知列的处理风格一致——未知列变成 `extra`，这里未知 key 直接忽略即可，无需报错）。
- Group 节点、未注册 encoder 的自定义类型：明确报错，不做静默降级。

## 测试计划

- `tests/test_types_registry.py`：新增 `int/hex/bcd/string` 的 encoder/`encode_bits` 单测，覆盖正常值、边界值（最大值、空、超长/超位宽）、非法格式。
- `tests/test_stream_serializer.py`（新建）：
  - 纯字节字段序列化
  - 位字段打包（多个不同位宽字段打包进同一字节，大小端各一组）
  - Group 节点报错
  - 缺失字段值报错
  - 未注册 encoder 类型报错
  - 往返一致性：用 `serialize_stream` 生成的字节喂回 `parse_stream`，还原出的字段值应与输入一致（用新的 `trade_msg_demo.xml` 配置和 `multi_bit_demo` 配置各跑一次）
- `tests/test_model.py`：如需要，补充 `trade_msg_demo.xml` 的 XML↔树 往返测试（可选，视现有覆盖是否已充分参数化）。
- 手动验证：启动 `app.py`，在 `/serialize` 页面选择 `trade_msg_demo`，逐字段填值生成十六进制流，再到 `/parse` 页面用同一份 hex 解析回去，核对字段值一致。

## 范围声明（本次不做）

- 不支持 `<Group>`（重复分组）的序列化。
- 不为 `xor_checksum`、`nibble_flags` 等自定义类型注册序列化 encoder（预留扩展点，用户可仿照内置类型自行在 `custom_types.py` 里补充）。
- 不做校验和自动计算（如 `checksum` 字段仍需用户手动填入十六进制值）。
