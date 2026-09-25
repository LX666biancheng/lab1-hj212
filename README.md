# 实验一：Hello World 与 HJ212-2017 环保协议报文解析类库

本仓库为《编程基本功练习》实验一成果，包含两部分内容：

| 序号 | 内容 | 文件 |
| :--- | :--- | :--- |
| （1） | Hello World 程序 | `hello_world.py` |
| （2） | HJ212-2017 协议报文解析 Python 类库 | `hj212_parser.py` |

---

## 一、目录结构

```
lab1-hj212/
├── hello_world.py          # 练习（1）Hello World
├── hj212_parser.py         # 练习（2）HJ212Parser 类库（核心）
├── test_hj212_parser.py    # 单元测试（28 个用例，全部通过）
├── README.md               # 本说明文档
└── .gitignore
```

## 二、运行环境

* Python 3.7 及以上（开发与验证环境为 Python 3.13.14）
* 仅使用标准库（`re`、`typing`、`unittest`、`json`），**无需安装任何第三方依赖**

```bash
python --version
```

> Windows 终端若出现中文乱码，先执行 `chcp 65001` 切换到 UTF-8 代码页。

## 三、快速开始

### 1. 运行 Hello World

```bash
python hello_world.py
```

输出：

```
Hello World
```

### 2. 运行类库自带的演示程序

```bash
python hj212_parser.py
```

输出（节选）：

```
报文内容 ： ##0214QN=20230101120000000;ST=32;CN=2011;...&&A3FE\r\n
数据段长度： 214
CRC16     ： A3FE
格式合法 ： True
CRC 校验  ： True
数据段解析： {"QN": "20230101120000000", ..., "CP": {"DataTime": "20230101120000", "RtdData": [...]}}
监测因子  ： { "count": 3, "values": {"w01001": 7.5, "w01018": 12.3, "w01017": 45.6}, ... }
```

### 3. 运行单元测试

```bash
python -m unittest test_hj212_parser -v
```

```
Ran 28 tests in 0.006s

OK
```

### 4. 在代码中调用

```python
from hj212_parser import HJ212Parser

parser = HJ212Parser()

# 也可用 build_message 由数据段生成一条带正确长度域与 CRC 的完整报文
message = parser.build_message(
    "QN=20230101120000000;ST=32;CN=2011;PW=123456;MN=88888880000001;Flag=0;"
    "CP=&&DataTime=20230101120000;RtdData=[{RtdCode=w01001,Value=7.5,Flag=N}]&&"
)

parser.is_valid_message(message)         # True  —— 报文格式是否正确
parser.validate_crc(message)             # True  —— 基于 ANSI 标准的 CRC16 校验
parser.parse_data_segment(message)       # dict  —— 数据段全部键值对
parser.extract_monitoring_data(message)  # dict  —— 监测因子及其数值
```

---

## 四、HJ212-2017 报文结构

```
┌────┬────────┬──────────────────────────────────────────────┬────────┬────────┐
│ ## │  LLLL  │                  数据段                       │  CCCC  │ \r\n   │
└────┴────────┴──────────────────────────────────────────────┴────────┴────────┘
  包头   长度域                    数据段                        CRC域    包尾
  2字节  4位十进制                                             4位十六进制 2字节
```

| 部分 | 长度 | 说明 |
| :--- | :--- | :--- |
| 包头 | 2 字节 | 固定为 `##` |
| 长度域 | 4 位 | 十进制数字，表示**数据段**的字符（字节）数，不含包头、长度域、CRC 域、包尾 |
| 数据段 | 变长 | `QN=…;ST=…;CN=…;PW=…;MN=…;Flag=…;CP=&&…&&` |
| CRC 域 | 4 位 | 数据段的 CRC16 校验值，十六进制大写 |
| 包尾 | 2 字节 | 固定为 `\r\n`（CR + LF） |

### 数据段字段

| 字段 | 说明 |
| :--- | :--- |
| `QN` | 请求编号，20 位，格式 `yyMMddHHmmssSSS` + 5 位流水号 |
| `ST` | 系统编码，2 位（如 `32` 表示水污染源在线监测系统） |
| `CN` | 命令编码，3~4 位（如 `2011` 上传污染物实时数据） |
| `PW` | 访问密码，6 位（部分设备写作 `PN`，两者等价） |
| `MN` | 设备唯一标识，24 位 |
| `Flag` | 标志位，1~3 位 |
| `CP` | 命令参数（真正的业务数据），以 `&&` 包裹 |

### CP 的三种常见写法

本类库**同时兼容**以下三种写法：

**① HJ212-2017 数组写法（国标推荐）**

```
CP=&&DataTime=20230101120000;RtdData=[{RtdCode=w01001,Value=7.5,Flag=N},{RtdCode=w01018,Value=12.3,Flag=N}]&&
```

**② 传统扁平写法**

```
CP=&&DataTime=20230101120000;RtdData=w01001-Rtd=7.5,w01001-Flag=N,w01018-Rtd=12.3,w01018-Flag=N&&
```

**③ CP 内因子平铺写法**

```
CP=&&DataTime=20230101120000;w01001-Rtd=7.5;w01001-Flag=N;w01018-Rtd=12.3&&
```

---

## 五、CRC16 校验算法

HJ212-2017 使用 **ANSI CRC16**（与 MODBUS CRC16 一致），参数如下：

| 参数 | 取值 |
| :--- | :--- |
| 初始值 | `0xFFFF` |
| 多项式 | `0xA001`（即 `0x8005` 的反射形式） |
| 输入数据反射 | 是 |
| 输出数据反射 | 是 |
| 结果异或值 | `0x0000` |
| 校验范围 | **仅数据段**，不含包头、长度域、CRC 域、包尾 |

核心实现（`hj212_parser.py` 中的 `crc16`）：

```python
crc = 0xFFFF
for byte in data:
    crc ^= byte
    for _ in range(8):
        if crc & 0x0001:
            crc = (crc >> 1) ^ 0xA001
        else:
            crc >>= 1
return crc & 0xFFFF
```

**算法正确性验证**：对标准测试串 `"123456789"` 计算 CRC-16/MODBUS，
结果应为 `0x4B37`，单元测试 `TestCrc16.test_standard_check_value` 已覆盖该断言。

---

## 六、核心 API 说明

### 1. `is_valid_message(message) -> bool`

检查报文格式是否正确。依次校验包头、包尾、长度域格式、
**长度域与实际数据段长度是否一致**、CRC 域格式、数据段 ASCII 合法性，
严格模式下还会校验 `QN / ST / CN / MN` 必需字段。

出错时**不抛异常**，统一返回 `False`。

### 2. `validate_crc(message) -> bool`

按 ANSI 标准计算数据段的 CRC16，并与报文中的 4 位 CRC 域比较
（大小写不敏感）。报文结构非法时返回 `False`。

### 3. `parse_data_segment(message) -> dict`

解析数据段，返回包含所有键值对的字典。`CP` 字段的外层 `&&` 会被剥离并
**嵌套展开**（CP 内部的键不会泄漏到顶层）。所有值均按**原始文本**返回，保证无损。

```python
{
    "QN": "20230101120000000",
    "ST": "32",
    "CN": "2011",
    "PW": "123456",
    "MN": "88888880000001",
    "Flag": "0",
    "CP": {
        "DataTime": "20230101120000",
        "RtdData": [
            {"RtdCode": "w01001", "Value": "7.5", "Flag": "N"},
            {"RtdCode": "w01018", "Value": "12.3", "Flag": "N"},
        ],
    },
}
```

### 4. `extract_monitoring_data(message) -> dict`

从 `CP` 字段中提取所有监测因子及其数值，完成数值转换与中文名称封装。

```python
{
    "DataTime": "20230101120000",        # 数据时间
    "CN": "2011",                        # 命令编码
    "count": 3,                          # 因子个数
    "values": {"w01001": 7.5, "w01018": 12.3, "w01017": 45.6},
    "factors": {
        "w01001": {
            "code": "w01001",
            "name": "pH值",              # 来自内置参考表，未知编码为 None
            "value": 7.5,                # 已转为 int/float，无效应为 None
            "flag": "N",
            "data_type": "RtdData",      # 所在数组/字段名
            "extra": {},                 # 其他附属字段
        },
        # ...
    },
    "by_type": {"RtdData": {"w01001": 7.5, "w01018": 12.3, "w01017": 45.6}},
}
```

### 5. 辅助方法

| 方法 | 说明 |
| :--- | :--- |
| `crc16(data)` / `crc16_hex(data)` | 计算 CRC16 整数值 / 4 位大写十六进制字符串 |
| `build_message(data_segment)` | 由数据段自动组包（自动填长度域与 CRC 域） |
| `split_message(message)` | 拆分为 `(长度域, 数据段, CRC域)` |
| `parse(message)` | 一次性返回元信息 + 数据段 + 监测因子 |
| `cp_raw(message)` | 返回 CP 字段原始文本，便于调试 |
| `split_frames(buffer)` | 从 TCP 粘包缓冲区中按长度域精确切分出完整报文 |

---

## 七、完整报文示例（CRC 已实测）

### 示例 1：HJ212-2017 数组写法（CN=2011 上传污染物实时数据）

数据段（214 字符，CRC = `A3FE`）：

```
QN=20230101120000000;ST=32;CN=2011;PW=123456;MN=88888880000001;Flag=0;CP=&&DataTime=20230101120000;RtdData=[{RtdCode=w01001,Value=7.5,Flag=N},{RtdCode=w01018,Value=12.3,Flag=N},{RtdCode=w01017,Value=45.6,Flag=N}]&&
```

完整报文：

```
##0214QN=20230101120000000;ST=32;CN=2011;PW=123456;MN=88888880000001;Flag=0;CP=&&DataTime=20230101120000;RtdData=[{RtdCode=w01001,Value=7.5,Flag=N},{RtdCode=w01018,Value=12.3,Flag=N},{RtdCode=w01017,Value=45.6,Flag=N}]&&A3FE\r\n
```

提取结果：`w01001 = 7.5`（pH值）、`w01018 = 12.3`（氨氮）、`w01017 = 45.6`（化学需氧量）

### 示例 2：传统扁平写法

数据段（167 字符，CRC = `3EA6`）：

```
QN=20230101120000000;ST=32;CN=2011;PW=123456;MN=88888880000001;Flag=0;CP=&&DataTime=20230101120000;RtdData=w01001-Rtd=7.5,w01001-Flag=N,w01018-Rtd=12.3,w01018-Flag=N&&
```

完整报文：

```
##0167QN=20230101120000000;ST=32;CN=2011;PW=123456;MN=88888880000001;Flag=0;CP=&&DataTime=20230101120000;RtdData=w01001-Rtd=7.5,w01001-Flag=N,w01018-Rtd=12.3,w01018-Flag=N&&3EA6\r\n
```

### 示例 3：CP 内因子平铺写法

数据段（145 字符，CRC = `85C7`）：

```
##0145QN=20230101120000000;ST=32;CN=2011;PW=123456;MN=88888880000001;Flag=0;CP=&&DataTime=20230101120000;w01001-Rtd=7.5;w01001-Flag=N;w01018-Rtd=12.3&&85C7\r\n
```

---

## 八、内置监测因子名称参考表

`hj212_parser.py` 中 `DEFAULT_FACTOR_NAMES` 提供了常用因子编码到中文名称的映射，
**该表为非规范性参考**，正式项目请以 HJ212-2017 附录 B《监测参数编码表》为准。
可通过构造参数覆盖或扩展：

```python
parser = HJ212Parser(factor_names={"w01001": "PH", "a01018": "SO2"})
```

已收录：

| 编码 | 名称 | 编码 | 名称 |
| :--- | :--- | :--- | :--- |
| `w01001` | pH值 | `a01001` | 温度 |
| `w01002` | 浊度 | `a01002` | 湿度 |
| `w01003` | 悬浮物 | `a01003` | 压力 |
| `w01009` | 溶解氧 | `a01004` | 流速 |
| `w01010` | 水温 | `a01005` | 流量 |
| `w01014` | 电导率 | `a01011` | 氧含量 |
| `w01017` | 化学需氧量 | `a01017` | 烟尘 |
| `w01018` | 氨氮 | `a01018` | 二氧化硫 |
| `w01019` | 总磷 | `a01019` | 氮氧化物 |
| `w01020` | 总氮 | | |

---

## 九、常见问题

**Q1：`is_valid_message` 返回 `False` 但看不出原因？**
`is_valid_message` 按设计只返回布尔值。需要定位原因时，可捕获异常：

```python
from hj212_parser import HJ212FormatError

try:
    parser.split_message(message)
except HJ212FormatError as exc:
    print("格式错误：", exc)
```

**Q2：报文长度域与数据段长度不一致？**
长度域统计的是**数据段**字符数，不含 `##`、长度域自身、CRC 域和 `\r\n`。
中文字符为非 ASCII，本类库会直接判定报文非法。建议统一使用 `build_message()` 组包。

**Q3：`validate_crc` 一直失败？**
确认 CRC 只对**数据段**计算，且多项式方向为 `0xA001`（反射）。可用
`crc16("123456789") == 0x4B37` 自检算法实现是否正确。

**Q4：终端中文乱码？**
执行 `chcp 65001` 切换终端为 UTF-8，或设置环境变量 `PYTHONUTF8=1`。

---

## 十、参考资料

* HJ212-2017《污染物在线监控（监测）系统数据传输标准》
* 生态环境部标准文本：[mee.gov.cn](https://www.mee.gov.cn/ywgz/fgbz/bz/bzwb/jcffbz/)

---

作者：lx060921
