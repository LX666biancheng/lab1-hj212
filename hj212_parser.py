# -*- coding: utf-8 -*-
"""
hj212_parser.py —— HJ212-2017《污染物在线监控（监测）系统数据传输标准》报文解析类库

一、报文结构
------------------------------------------------------------------
    ##LLLL<数据段>CCCC\\r\\n

    ##       包头，固定 2 字节
    LLLL     数据段长度，4 位十进制数字，表示「数据段」的字符（字节）数
    数据段   QN=...;ST=...;CN=...;PW=...;MN=...;Flag=...;CP=&&...&&
    CCCC     数据段 CRC16 校验值，4 位十六进制（大写）
    \\r\\n    包尾，固定 CR + LF 两字节

二、CRC16 算法参数（ANSI / MODBUS 型）
------------------------------------------------------------------
    初始值            0xFFFF
    多项式            0xA001（即 0x8005 的反射形式）
    输入数据反射      是
    输出数据反射      是
    结果异或值        0x0000
    校验范围          仅「数据段」，不含包头、长度域、CRC 域、包尾

三、数据段字段
------------------------------------------------------------------
    QN     请求编号，20 位，格式 yyMMddHHmmssSSS + 5 位流水号
    ST     系统编码，2 位
    CN     命令编码，3~4 位
    PW     访问密码，6 位（部分设备写作 PN，两者等价）
    MN     设备唯一标识，24 位
    Flag   标志位，1~3 位
    CP     命令参数（数据段内容），以 && 包裹

四、快速使用
------------------------------------------------------------------
    from hj212_parser import HJ212Parser

    parser = HJ212Parser()
    msg = parser.build_message("QN=20230101120000000;ST=32;CN=2011;...;CP=&&...&&")

    parser.is_valid_message(msg)          # True / False
    parser.validate_crc(msg)              # True / False
    parser.parse_data_segment(msg)        # 数据段全部键值对
    parser.extract_monitoring_data(msg)   # 监测因子及其数值

作者：lx060921
版本：1.0.0
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple, Union

__version__ = "1.0.0"
__all__ = [
    "HJ212Parser",
    "HJ212Error",
    "HJ212FormatError",
    "HJ212CrcError",
]


# --------------------------------------------------------------------------- #
# 异常定义
# --------------------------------------------------------------------------- #
class HJ212Error(Exception):
    """HJ212 相关错误的基类。"""


class HJ212FormatError(HJ212Error):
    """报文格式非法（包头、包尾、长度域、CRC 域或字段结构不合法）。"""


class HJ212CrcError(HJ212Error):
    """报文 CRC 校验失败。"""


# --------------------------------------------------------------------------- #
# 解析器
# --------------------------------------------------------------------------- #
class HJ212Parser:
    """HJ212-2017 环保协议报文解析器。

    :param encoding: 报文编码，HJ212 规定为 ASCII。
    :param strict:   严格模式。为 True 时，``is_valid_message`` 还会校验
                     QN / ST / CN / MN 等必需字段是否存在。
    :param factor_names: 自定义「监测因子编码 -> 中文名称」映射，
                     会与内置参考表合并（同键以自定义值为准）。
    """

    # ---------- 协议常量 ----------
    START_FLAG: str = "##"
    END_FLAG: str = "\r\n"
    FIELD_SEP: str = ";"
    KV_SEP: str = "="
    CP_FLAG: str = "&&"

    LENGTH_WIDTH: int = 4
    CRC_WIDTH: int = 4

    # ---------- CRC16 参数 ----------
    CRC_INIT: int = 0xFFFF
    CRC_POLY: int = 0xA001
    CRC_MASK: int = 0xFFFF

    # ---------- 字段约束 ----------
    #: 标准要求必须出现的字段（PW 与 PN 二者之一即可）
    REQUIRED_FIELDS: Tuple[str, ...] = ("QN", "ST", "CN", "MN")

    # ---------- 内置正则 ----------
    _HEX4_RE = re.compile(r"^[0-9A-Fa-f]{4}$")
    #: 传统扁平写法中的键，如 w01001-Rtd、a01018-Flag
    _FACTOR_KIND_RE = re.compile(r"^(?P<code>[A-Za-z]{1,4}\d{2,6})-(?P<kind>[A-Za-z]+)$")
    #: 在文本中寻找传统扁平写法的键值对
    _LEGACY_PAIR_RE = re.compile(r"[A-Za-z]{1,4}\d{2,6}-[A-Za-z]+\s*=")
    #: 数组中的单个对象
    _ITEM_RE = re.compile(r"\{([^{}]*)\}")
    #: 形如 w01001=7.5 的简化写法（仅用于兜底）
    _SIMPLE_FACTOR_RE = re.compile(r"(?<![\w-])(?P<code>[A-Za-z]{1,2}\d{2,6})\s*=\s*(?P<value>[^,;&\[\]]+)")
    #: DataTime 字段
    _DATATIME_RE = re.compile(r"DataTime\s*=\s*([0-9]{10,20})")

    #: 常用监测因子编码参考表。
    #: 注意：本表为便于阅读的「非规范性」参考，可通过 ``factor_names`` 参数覆盖或扩展；
    #: 正式项目请以 HJ212-2017 附录 B《监测参数编码表》为准。
    DEFAULT_FACTOR_NAMES: Dict[str, str] = {
        # 水污染源（w 系列）
        "w01001": "pH值",
        "w01002": "浊度",
        "w01003": "悬浮物",
        "w01009": "溶解氧",
        "w01010": "水温",
        "w01014": "电导率",
        "w01017": "化学需氧量",
        "w01018": "氨氮",
        "w01019": "总磷",
        "w01020": "总氮",
        # 废气 / 烟气（a 系列）
        "a01001": "温度",
        "a01002": "湿度",
        "a01003": "压力",
        "a01004": "流速",
        "a01005": "流量",
        "a01011": "氧含量",
        "a01017": "烟尘",
        "a01018": "二氧化硫",
        "a01019": "氮氧化物",
    }

    #: 传统扁平写法中表示「数值」的类别名（小写）
    _VALUE_KINDS = frozenset({"rtd", "value", "avg", "zsrtd"})

    def __init__(
        self,
        encoding: str = "ascii",
        strict: bool = True,
        factor_names: Optional[Dict[str, str]] = None,
    ) -> None:
        self.encoding = encoding
        self.strict = strict
        self.factor_names: Dict[str, str] = dict(self.DEFAULT_FACTOR_NAMES)
        if factor_names:
            self.factor_names.update(factor_names)

    # ===================================================================== #
    # 一、报文格式合法性验证
    # ===================================================================== #
    def is_valid_message(self, message: Union[str, bytes]) -> bool:
        """检查报文格式是否正确。

        依次校验：

        1. 包头为 ``##``、包尾为 ``\\r\\n``；
        2. 长度域为 4 位十进制数字；
        3. 长度域数值 == 数据段实际字符数；
        4. CRC 域为 4 位十六进制字符；
        5. 数据段为非空 ASCII 文本，且顶层为 ``KEY=VALUE`` 结构；
        6. 严格模式下还需包含 QN / ST / CN / MN 等必需字段。

        :param message: 完整报文（``str`` 或 ``bytes``）。
        :return: 格式合法返回 ``True``，否则返回 ``False``（本方法不抛异常）。
        """
        try:
            self._check_structure(message)
            return True
        except HJ212Error:
            return False
        except Exception:  # pragma: no cover - 兜底，保证方法只返回布尔值
            return False

    def _check_structure(self, message: Union[str, bytes]) -> Tuple[str, str, str]:
        """执行全部结构校验，合法时返回 ``(长度域, 数据段, CRC域)``，否则抛出异常。"""
        text = self._to_text(message)

        # 1) 包头 / 包尾
        if not text.startswith(self.START_FLAG):
            raise HJ212FormatError("报文缺少包头 '##'")
        if not text.endswith(self.END_FLAG):
            raise HJ212FormatError(r"报文缺少包尾 '\r\n'")

        body = text[len(self.START_FLAG) : -len(self.END_FLAG)]
        head_len = self.LENGTH_WIDTH + self.CRC_WIDTH
        if len(body) < head_len:
            raise HJ212FormatError("报文长度不足，缺少长度域或 CRC 域")

        length_field = body[: self.LENGTH_WIDTH]
        crc_field = body[-self.CRC_WIDTH :]
        segment = body[self.LENGTH_WIDTH : -self.CRC_WIDTH]

        # 2) 长度域
        if not length_field.isdigit():
            raise HJ212FormatError(f"长度域必须为 4 位十进制数字，当前为 {length_field!r}")

        # 3) 长度一致性
        declared = int(length_field)
        actual = len(segment)
        if declared != actual:
            raise HJ212FormatError(
                f"长度域声明 {declared}，数据段实际长度 {actual}，两者不一致"
            )

        # 4) CRC 域
        if not self._HEX4_RE.match(crc_field):
            raise HJ212FormatError(f"CRC 域必须为 4 位十六进制字符，当前为 {crc_field!r}")

        # 5) 数据段内容
        if not segment:
            raise HJ212FormatError("数据段为空")
        if not self._is_ascii(segment):
            raise HJ212FormatError("数据段包含非 ASCII 字符")
        if self.KV_SEP not in segment:
            raise HJ212FormatError("数据段不是 KEY=VALUE 结构")

        pairs = self._iter_pairs(segment)
        if not pairs:
            raise HJ212FormatError("数据段未解析出任何字段")

        # 6) 必需字段
        if self.strict:
            keys = {k.upper() for k, _ in pairs}
            missing = [f for f in self.REQUIRED_FIELDS if f not in keys]
            if missing:
                raise HJ212FormatError("数据段缺少必需字段：" + ", ".join(missing))
            if "PW" not in keys and "PN" not in keys:
                # 密码字段并非所有命令都强制，仅作提示性校验，不判失败
                pass

        return length_field, segment, crc_field

    @staticmethod
    def _is_ascii(text: str) -> bool:
        try:
            text.encode("ascii")
            return True
        except UnicodeEncodeError:
            return False

    # ===================================================================== #
    # 二、CRC16（ANSI）校验
    # ===================================================================== #
    def crc16(self, data: Union[str, bytes]) -> int:
        """计算 ANSI CRC16（初始值 0xFFFF，多项式 0xA001）。

        采用逐位「右移 + 条件异或」实现，等价于标准 MODBUS/ANSI 算法：

        .. code-block:: text

            crc = 0xFFFF
            for byte in data:
                crc ^= byte
                for _ in range(8):
                    crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
            return crc & 0xFFFF

        :param data: 待校验数据（字符串按 :attr:`encoding` 编码，默认 ASCII）。
        :return: 16 位无符号整数校验值。
        """
        if isinstance(data, str):
            data = data.encode(self.encoding)

        crc = self.CRC_INIT
        for byte in data:
            crc ^= byte
            for _ in range(8):
                if crc & 0x0001:
                    crc = (crc >> 1) ^ self.CRC_POLY
                else:
                    crc >>= 1
        return crc & self.CRC_MASK

    def crc16_hex(self, data: Union[str, bytes]) -> str:
        """返回 4 位大写十六进制形式的 CRC16 字符串。"""
        return f"{self.crc16(data):04X}"

    def validate_crc(self, message: Union[str, bytes]) -> bool:
        """校验报文携带的 CRC 值是否正确。

        校验范围为「数据段」，与报文第 3~6 位的长度域无关。
        报文结构非法时返回 ``False``。

        :param message: 完整报文。
        :return: CRC 正确返回 ``True``，否则返回 ``False``。
        """
        try:
            _, segment, crc_field = self.split_message(message)
        except HJ212Error:
            return False
        except Exception:  # pragma: no cover
            return False
        return self.crc16(segment) == int(crc_field, 16)

    def build_message(self, data_segment: str) -> str:
        """按协议拼接一条完整报文（自动计算长度域与 CRC 域）。

        便于构造测试报文，也便于现场机/上位机在应答时组包。

        :param data_segment: 数据段，例如
            ``"QN=...;ST=32;CN=2011;PW=123456;MN=...;Flag=0;CP=&&...&&"``
        :return: 形如 ``##LLLL<数据段>CCCC\\r\\n`` 的完整报文。
        """
        segment = data_segment.strip()
        if not segment:
            raise HJ212FormatError("数据段不能为空")
        length = len(segment)
        if length > 9999:
            raise HJ212FormatError("数据段长度超过 4 位长度域上限 9999")
        return f"{self.START_FLAG}{length:04d}{segment}{self.crc16_hex(segment)}{self.END_FLAG}"

    # ===================================================================== #
    # 三、数据段结构化解析
    # ===================================================================== #
    def parse_data_segment(self, message: Union[str, bytes]) -> Dict[str, Any]:
        """解析数据段，返回包含所有键值对的字典。

        返回结构：

        .. code-block:: python

            {
                "QN": "20230101120000000",
                "ST": "32",
                "CN": "2011",
                "PW": "123456",
                "MN": "88888880000001",
                "Flag": "0",
                # CP 外层 && 已剥离；内部再按写法展开：
                #  * 2017 数组写法 -> {名称: [ {键: 值}, ... ]}
                #  * 传统扁平写法 -> {名称: [ {"code":..., "kind":..., "value":...}, ... ]}
                "CP": {
                    "DataTime": "20230101120000",
                    "RtdData": [
                        {"RtdCode": "w01001", "Value": "7.5", "Flag": "N"},
                    ],
                },
            }

        .. note::
           所有值均按原始文本返回（不做数值转换），以保证解析结果无损；
           需要数值请使用 :meth:`extract_monitoring_data`。

        :param message: 完整报文。
        :raises HJ212FormatError: 报文结构非法时抛出。
        """
        _, segment, _ = self.split_message(message)
        data: Dict[str, Any] = {}
        for key, value in self._iter_pairs(segment):
            if key.upper() == "CP":
                data[key] = self._parse_cp(value)
            else:
                data[key] = value
        return data

    def _parse_cp(self, cp_text: str) -> Dict[str, Any]:
        """解析 CP 字段内部内容（自动剥离外层 ``&&``）。"""
        text = cp_text.strip()
        while text.startswith(self.CP_FLAG):
            text = text[len(self.CP_FLAG) :]
        while text.endswith(self.CP_FLAG):
            text = text[: -len(self.CP_FLAG)]
        text = text.strip()
        if not text:
            return {}

        result: Dict[str, Any] = {}
        for key, value in self._iter_pairs(text):
            if value.startswith("[") and value.endswith("]"):
                # 2017 版数组写法
                result[key] = self._parse_data_array(value)
            elif self._LEGACY_PAIR_RE.search(value):
                # 传统扁平写法，例如 RtdData=w01001-Rtd=7.5,w01001-Flag=N
                result[key] = self._parse_legacy_items(value)
            else:
                result[key] = value
        return result

    def _parse_data_array(self, text: str) -> List[Dict[str, str]]:
        """解析 ``[{RtdCode=w01001,Value=7.5,Flag=N}, ...]`` 形式的数组。"""
        body = text.strip()
        if body.startswith("["):
            body = body[1:]
        if body.endswith("]"):
            body = body[:-1]

        items: List[Dict[str, str]] = []
        for chunk in self._ITEM_RE.findall(body):
            item: Dict[str, str] = {}
            for key, value in self._iter_pairs(chunk, ","):
                item[key] = value
            if item:
                items.append(item)

        # 兜底：数组内直接使用传统扁平写法
        if not items and self._LEGACY_PAIR_RE.search(body):
            return self._parse_legacy_items(body)
        return items

    def _parse_legacy_items(self, text: str) -> List[Dict[str, str]]:
        """解析 ``w01001-Rtd=7.5,w01001-Flag=N`` 形式的传统键值对列表。"""
        items: List[Dict[str, str]] = []
        for token in self._split_top_level(text, ","):
            if self.KV_SEP not in token:
                continue
            key, _, value = token.partition(self.KV_SEP)
            key, value = key.strip(), value.strip()
            matched = self._FACTOR_KIND_RE.match(key)
            if matched:
                items.append(
                    {
                        "code": matched.group("code"),
                        "kind": matched.group("kind"),
                        "value": value,
                    }
                )
            else:
                items.append({"code": key, "kind": "Value", "value": value})
        return items

    def split_message(self, message: Union[str, bytes]) -> Tuple[str, str, str]:
        """拆分报文，返回 ``(长度域, 数据段, CRC域)``。

        :raises HJ212FormatError: 报文结构非法时抛出。
        """
        return self._check_structure(message)

    # ===================================================================== #
    # 四、监测因子提取与封装
    # ===================================================================== #
    def extract_monitoring_data(self, message: Union[str, bytes]) -> Dict[str, Any]:
        """从 CP 字段中提取所有监测因子及其数值。

        同时兼容两种主流写法：

        * **HJ212-2017 数组写法**
          ``CP=&&DataTime=20230101120000;RtdData=[{RtdCode=w01001,Value=7.5,Flag=N}]&&``
        * **传统扁平写法**
          ``CP=&&RtdData=w01001-Rtd=7.5,w01001-Flag=N&&``

        返回结构：

        .. code-block:: python

            {
                "DataTime": "20230101120000",     # 数据时间，取不到为 None
                "CN": "2011",                     # 命令编码
                "count": 2,                       # 因子个数
                "values": {"w01001": 7.5, ...},   # 因子编码 -> 数值（数值已转 float/int）
                "factors": {                      # 因子编码 -> 完整信息
                    "w01001": {
                        "code": "w01001",
                        "name": "pH值",           # 来自参考表，未知编码为 None
                        "value": 7.5,
                        "flag": "N",
                        "data_type": "RtdData",   # 所在的数组/字段名
                        "extra": {},              # 其他附属字段
                    },
                },
                "by_type": {                      # 按数组/字段名分组
                    "RtdData": {"w01001": 7.5},
                },
            }

        :param message: 完整报文。
        :raises HJ212FormatError: 报文结构非法时抛出。
        """
        _, segment, _ = self.split_message(message)
        data = self.parse_data_segment(message)

        cp = data.get("CP")
        if not isinstance(cp, dict):
            cp = {}

        factors: Dict[str, Dict[str, Any]] = {}
        by_type: Dict[str, Dict[str, Any]] = {}

        for name, value in cp.items():
            if isinstance(value, list):
                # 2017 版数组写法：[{RtdCode=..,Value=..}, ...]
                # 或传统扁平写法：[{code=..,kind=..,value=..}, ...]
                for item in value:
                    if isinstance(item, dict):
                        self._register_factor(factors, by_type, item, name)
                continue

            kind_match = self._FACTOR_KIND_RE.match(name)
            if kind_match:
                # 顶层直接写因子：DataTime=...;w01001-Rtd=7.5;w01001-Flag=N
                self._register_factor(
                    factors,
                    by_type,
                    {
                        "code": kind_match.group("code"),
                        "kind": kind_match.group("kind"),
                        "value": value,
                    },
                    "CP",
                )
                continue

            if self._SIMPLE_FACTOR_RE.fullmatch(name):
                # 兜底：形如 w01001=7.5 的简化写法
                self._register_factor(
                    factors,
                    by_type,
                    {"code": name, "kind": "Value", "value": value},
                    "CP",
                )

        # ---- 数据时间与命令编码 ----
        data_time = None
        cp_part = data.get("CP")
        if isinstance(cp_part, dict) and isinstance(cp_part.get("DataTime"), str):
            data_time = cp_part["DataTime"]
        if not data_time:
            found = self._DATATIME_RE.search(segment)
            data_time = found.group(1) if found else None

        values = {code: info["value"] for code, info in factors.items()}

        return {
            "DataTime": data_time,
            "CN": data.get("CN"),
            "count": len(factors),
            "values": values,
            "factors": factors,
            "by_type": by_type,
        }

    def _register_factor(
        self,
        factors: Dict[str, Dict[str, Any]],
        by_type: Dict[str, Dict[str, Any]],
        item: Dict[str, str],
        data_type: str,
    ) -> None:
        """把单个因子条目登记进 ``factors`` / ``by_type``。"""
        code, value, flag, extra = self._normalize_item(item)
        if not code:
            return

        number = self._to_number(value)
        info = factors.get(code)
        if info is None:
            info = {
                "code": code,
                "name": self.factor_names.get(code) or self.factor_names.get(code.lower()),
                "value": number,
                "flag": flag,
                "data_type": data_type,
                "extra": dict(extra),
            }
            factors[code] = info
        else:
            # 同一因子分散在多条记录中（如 -Rtd 与 -Flag 分开写）
            if number is not None:
                info["value"] = number
            if flag is not None:
                info["flag"] = flag
            info["extra"].update(extra)

        if number is not None:
            by_type.setdefault(data_type, {})[code] = number

    @staticmethod
    def _normalize_item(item: Dict[str, str]) -> Tuple[Optional[str], Optional[str], Optional[str], Dict[str, str]]:
        """把两种写法的因子条目统一成 ``(编码, 数值, 标志, 其他)``。"""
        # 传统扁平写法：{"code":..., "kind":..., "value":...}
        if "kind" in item and "code" in item:
            kind = item["kind"]
            value = item.get("value")
            if kind.lower() in HJ212Parser._VALUE_KINDS:
                return item["code"], value, None, {}
            if kind.lower() == "flag":
                return item["code"], None, value, {}
            return item["code"], None, None, {kind: value}

        # 2017 数组写法：大小写不敏感的键名
        lowered = {str(k).lower(): v for k, v in item.items()}
        code = (
            lowered.get("rtdcode")
            or lowered.get("code")
            or lowered.get("polid")
            or lowered.get("factorcode")
        )
        value = lowered.get("value")
        if value is None:
            value = lowered.get("rtd")
        flag = lowered.get("flag")
        consumed = {"rtdcode", "code", "polid", "factorcode", "value", "rtd", "flag"}
        extra = {k: v for k, v in item.items() if str(k).lower() not in consumed}
        return code, value, flag, extra

    @staticmethod
    def _to_number(value: Optional[str]) -> Union[int, float, None]:
        """把因子数值文本转换为 ``int`` / ``float``；无法转换或为占位符时返回 ``None``。"""
        if value is None:
            return None
        text = str(value).strip()
        if text == "" or text.upper() in {"N", "NULL", "NONE", "-"}:
            return None
        try:
            return int(text)
        except ValueError:
            pass
        try:
            return float(text)
        except ValueError:
            return None

    # ===================================================================== #
    # 五、便捷方法
    # ===================================================================== #
    def parse(self, message: Union[str, bytes]) -> Dict[str, Any]:
        """一次性返回报文的全部信息（元信息 + 数据段 + 监测因子）。"""
        length_field, segment, crc_field = self.split_message(message)
        return {
            "raw": self._to_text(message),
            "length": int(length_field),
            "segment": segment,
            "crc": crc_field.upper(),
            "crc_calc": self.crc16_hex(segment),
            "crc_ok": self.validate_crc(message),
            "valid": self.is_valid_message(message),
            "data": self.parse_data_segment(message),
            "monitoring": self.extract_monitoring_data(message),
        }

    @classmethod
    def split_frames(cls, buffer: str) -> List[str]:
        """从 TCP 粘包缓冲区中切分出完整报文列表。

        依据长度域精确定位每条报文的边界，剩余不完整的数据被丢弃。

        :param buffer: 接收缓冲区文本。
        :return: 完整报文列表。
        """
        frames: List[str] = []
        rest = buffer
        head_len = cls.LENGTH_WIDTH + cls.CRC_WIDTH

        while True:
            start = rest.find(cls.START_FLAG)
            if start < 0:
                break
            if len(rest) - start < len(cls.START_FLAG) + head_len + len(cls.END_FLAG):
                break
            length_field = rest[start + 2 : start + 2 + cls.LENGTH_WIDTH]
            if not length_field.isdigit():
                rest = rest[start + 2 :]
                continue
            total = 2 + cls.LENGTH_WIDTH + int(length_field) + cls.CRC_WIDTH + 2
            frame = rest[start : start + total]
            if len(frame) < total:
                break
            if frame.endswith(cls.END_FLAG):
                frames.append(frame)
            rest = rest[start + total :]
        return frames

    # ===================================================================== #
    # 六、内部工具
    # ===================================================================== #
    def _to_text(self, message: Union[str, bytes]) -> str:
        """把报文统一转换为 ``str``。"""
        if isinstance(message, (bytes, bytearray, memoryview)):
            raw = bytes(message)
            try:
                return raw.decode("ascii")
            except UnicodeDecodeError:
                return raw.decode(self.encoding, errors="replace")
        if isinstance(message, str):
            return message
        raise TypeError(f"报文类型必须是 str 或 bytes，实际为 {type(message).__name__}")

    @staticmethod
    def _split_top_level(text: str, sep: str) -> List[str]:
        """按 ``sep`` 切分，但忽略 ``&&...&&`` 与 ``[]`` ``{}`` ``()`` 内部的分隔符。

        CP 字段的内容本身以 ``;`` 分隔，外层由 ``&&`` 包裹，
        因此必须在遇到成对的 ``&&`` 时停止切分，否则 CP 内部的键值对会被误当成顶层字段。
        """
        parts: List[str] = []
        buf: List[str] = []
        depth = 0
        in_cp = False
        index = 0
        length = len(text)

        while index < length:
            if text.startswith("&&", index):
                in_cp = not in_cp
                buf.append("&&")
                index += 2
                continue

            char = text[index]
            if char in "[{(":
                depth += 1
            elif char in "]})":
                depth = max(0, depth - 1)

            if char == sep and depth == 0 and not in_cp:
                parts.append("".join(buf))
                buf = []
            else:
                buf.append(char)
            index += 1

        parts.append("".join(buf))
        return [p.strip() for p in parts if p.strip()]

    def _iter_pairs(self, text: str, sep: str = ";") -> List[Tuple[str, str]]:
        """按 ``sep`` 切分并拆成 ``(键, 值)`` 列表（只按第一个 ``=`` 拆分）。"""
        pairs: List[Tuple[str, str]] = []
        for token in self._split_top_level(text, sep):
            if self.KV_SEP not in token:
                continue
            key, _, value = token.partition(self.KV_SEP)
            pairs.append((key.strip(), value.strip()))
        return pairs

    def cp_raw(self, message: Union[str, bytes]) -> str:
        """返回 CP 字段的原始文本（含外层 ``&&``），便于调试与二次解析。"""
        _, segment, _ = self.split_message(message)
        for key, value in self._iter_pairs(segment):
            if key.upper() == "CP":
                return value
        return ""


# --------------------------------------------------------------------------- #
# 命令行演示
# --------------------------------------------------------------------------- #
if __name__ == "__main__":  # pragma: no cover
    import json

    demo = HJ212Parser()
    sample_segment = (
        "QN=20230101120000000;ST=32;CN=2011;PW=123456;MN=88888880000001;Flag=0;"
        "CP=&&DataTime=20230101120000;RtdData=["
        "{RtdCode=w01001,Value=7.5,Flag=N},"
        "{RtdCode=w01018,Value=12.3,Flag=N},"
        "{RtdCode=w01017,Value=45.6,Flag=N}]&&"
    )
    packet = demo.build_message(sample_segment)

    print("报文内容 ：", packet.replace("\r\n", "\\r\\n"))
    print("数据段长度：", len(sample_segment))
    print("CRC16     ：", demo.crc16_hex(sample_segment))
    print("格式合法 ：", demo.is_valid_message(packet))
    print("CRC 校验  ：", demo.validate_crc(packet))
    print("数据段解析：", json.dumps(demo.parse_data_segment(packet), ensure_ascii=False))
    print("监测因子  ：", json.dumps(demo.extract_monitoring_data(packet), ensure_ascii=False, indent=2))
