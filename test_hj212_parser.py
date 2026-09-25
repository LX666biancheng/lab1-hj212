# -*- coding: utf-8 -*-
"""
test_hj212_parser.py —— HJ212Parser 单元测试

运行方式：
    python -m unittest test_hj212_parser -v
"""

import unittest

from hj212_parser import HJ212Parser


# 2017 版数组写法（实时数据 CN=2011）
SEGMENT_2017 = (
    "QN=20230101120000000;ST=32;CN=2011;PW=123456;MN=88888880000001;Flag=0;"
    "CP=&&DataTime=20230101120000;RtdData=["
    "{RtdCode=w01001,Value=7.5,Flag=N},"
    "{RtdCode=w01018,Value=12.3,Flag=N},"
    "{RtdCode=w01017,Value=45.6,Flag=N}]&&"
)

# 传统扁平写法
SEGMENT_LEGACY = (
    "QN=20230101120000000;ST=32;CN=2011;PW=123456;MN=88888880000001;Flag=0;"
    "CP=&&DataTime=20230101120000;"
    "RtdData=w01001-Rtd=7.5,w01001-Flag=N,w01018-Rtd=12.3,w01018-Flag=N&&"
)

# CP 内直接平铺因子
SEGMENT_FLAT_CP = (
    "QN=20230101120000000;ST=32;CN=2011;PW=123456;MN=88888880000001;Flag=0;"
    "CP=&&DataTime=20230101120000;w01001-Rtd=7.5;w01001-Flag=N;w01018-Rtd=12.3&&"
)


class TestCrc16(unittest.TestCase):
    """ANSI CRC16 算法正确性。"""

    def setUp(self) -> None:
        self.parser = HJ212Parser()

    def test_standard_check_value(self) -> None:
        """CRC-16/MODBUS 对 "123456789" 的标准校验值为 0x4B37。"""
        self.assertEqual(self.parser.crc16("123456789"), 0x4B37)
        self.assertEqual(self.parser.crc16(b"123456789"), 0x4B37)
        self.assertEqual(self.parser.crc16_hex("123456789"), "4B37")

    def test_empty_input_returns_init_value(self) -> None:
        """无数据时循环不执行，结果为初始值 0xFFFF。"""
        self.assertEqual(self.parser.crc16(""), 0xFFFF)

    def test_known_message_crc(self) -> None:
        self.assertEqual(self.parser.crc16(SEGMENT_2017), 0xA3FE)


class TestIsValidMessage(unittest.TestCase):
    """报文格式合法性验证。"""

    def setUp(self) -> None:
        self.parser = HJ212Parser()
        self.packet = self.parser.build_message(SEGMENT_2017)

    def test_valid(self) -> None:
        self.assertTrue(self.parser.is_valid_message(self.packet))
        self.assertTrue(self.parser.is_valid_message(self.packet.encode("ascii")))

    def test_missing_start_flag(self) -> None:
        self.assertFalse(self.parser.is_valid_message(self.packet[1:]))

    def test_missing_end_flag(self) -> None:
        self.assertFalse(self.parser.is_valid_message(self.packet.rstrip("\r\n")))

    def test_wrong_length_field(self) -> None:
        bad = "##" + "0001" + self.packet[6:]
        self.assertFalse(self.parser.is_valid_message(bad))

    def test_non_numeric_length_field(self) -> None:
        bad = "##" + "ABCD" + self.packet[6:]
        self.assertFalse(self.parser.is_valid_message(bad))

    def test_bad_crc_field(self) -> None:
        bad = self.packet[:-4] + "ZZZZ" + "\r\n"
        self.assertFalse(self.parser.is_valid_message(bad))

    def test_empty(self) -> None:
        self.assertFalse(self.parser.is_valid_message(""))
        self.assertFalse(self.parser.is_valid_message("##\r\n"))

    def test_missing_required_field(self) -> None:
        segment = "QN=20230101120000000;ST=32;CP=&&DataTime=20230101120000&&"
        self.assertFalse(self.parser.is_valid_message(self.parser.build_message(segment)))
        # 非严格模式下仅校验结构
        self.assertTrue(
            HJ212Parser(strict=False).is_valid_message(self.parser.build_message(segment))
        )


class TestValidateCrc(unittest.TestCase):
    """CRC 校验。"""

    def setUp(self) -> None:
        self.parser = HJ212Parser()
        self.packet = self.parser.build_message(SEGMENT_2017)

    def test_correct(self) -> None:
        self.assertTrue(self.parser.validate_crc(self.packet))

    def test_tampered(self) -> None:
        tampered = self.packet.replace("Value=7.5", "Value=9.9")
        self.assertFalse(self.parser.validate_crc(tampered))

    def test_lowercase_crc_accepted(self) -> None:
        crc = self.parser.crc16_hex(SEGMENT_2017).lower()
        packet = f"##{len(SEGMENT_2017):04d}{SEGMENT_2017}{crc}\r\n"
        self.assertTrue(self.parser.validate_crc(packet))

    def test_malformed_returns_false(self) -> None:
        self.assertFalse(self.parser.validate_crc("这不是一条报文"))


class TestParseDataSegment(unittest.TestCase):
    """数据段结构化解析。"""

    def setUp(self) -> None:
        self.parser = HJ212Parser()

    def test_top_level_fields(self) -> None:
        data = self.parser.parse_data_segment(self.parser.build_message(SEGMENT_2017))
        self.assertEqual(data["QN"], "20230101120000000")
        self.assertEqual(data["ST"], "32")
        self.assertEqual(data["CN"], "2011")
        self.assertEqual(data["PW"], "123456")
        self.assertEqual(data["MN"], "88888880000001")
        self.assertEqual(data["Flag"], "0")

    def test_cp_is_nested_not_leaked(self) -> None:
        """CP 内部的键不得出现在顶层。"""
        data = self.parser.parse_data_segment(self.parser.build_message(SEGMENT_2017))
        self.assertNotIn("RtdData", data)
        self.assertIsInstance(data["CP"], dict)
        self.assertEqual(data["CP"]["DataTime"], "20230101120000")
        self.assertEqual(len(data["CP"]["RtdData"]), 3)
        self.assertEqual(
            data["CP"]["RtdData"][0], {"RtdCode": "w01001", "Value": "7.5", "Flag": "N"}
        )

    def test_legacy_cp(self) -> None:
        data = self.parser.parse_data_segment(self.parser.build_message(SEGMENT_LEGACY))
        items = data["CP"]["RtdData"]
        self.assertEqual(items[0], {"code": "w01001", "kind": "Rtd", "value": "7.5"})
        self.assertEqual(items[1], {"code": "w01001", "kind": "Flag", "value": "N"})


class TestExtractMonitoringData(unittest.TestCase):
    """监测因子提取与封装。"""

    def setUp(self) -> None:
        self.parser = HJ212Parser()

    def test_array_format(self) -> None:
        result = self.parser.extract_monitoring_data(self.parser.build_message(SEGMENT_2017))
        self.assertEqual(result["DataTime"], "20230101120000")
        self.assertEqual(result["CN"], "2011")
        self.assertEqual(result["count"], 3)
        self.assertEqual(result["values"], {"w01001": 7.5, "w01018": 12.3, "w01017": 45.6})
        self.assertEqual(result["factors"]["w01001"]["name"], "pH值")
        self.assertEqual(result["factors"]["w01001"]["flag"], "N")
        self.assertEqual(result["factors"]["w01001"]["data_type"], "RtdData")
        self.assertEqual(result["by_type"]["RtdData"]["w01018"], 12.3)

    def test_legacy_format(self) -> None:
        result = self.parser.extract_monitoring_data(self.parser.build_message(SEGMENT_LEGACY))
        self.assertEqual(result["values"], {"w01001": 7.5, "w01018": 12.3})
        self.assertEqual(result["factors"]["w01001"]["flag"], "N")
        self.assertEqual(result["factors"]["w01018"]["name"], "氨氮")

    def test_flat_cp_format(self) -> None:
        result = self.parser.extract_monitoring_data(self.parser.build_message(SEGMENT_FLAT_CP))
        self.assertEqual(result["values"], {"w01001": 7.5, "w01018": 12.3})

    def test_unknown_factor_name_is_none(self) -> None:
        segment = SEGMENT_2017.replace("w01001", "w99999")
        result = self.parser.extract_monitoring_data(self.parser.build_message(segment))
        self.assertIsNone(result["factors"]["w99999"]["name"])
        self.assertEqual(result["values"]["w99999"], 7.5)

    def test_custom_factor_names(self) -> None:
        parser = HJ212Parser(factor_names={"w01001": "PH"})
        result = parser.extract_monitoring_data(parser.build_message(SEGMENT_2017))
        self.assertEqual(result["factors"]["w01001"]["name"], "PH")
        self.assertEqual(result["factors"]["w01018"]["name"], "氨氮")

    def test_invalid_number_becomes_none(self) -> None:
        segment = SEGMENT_2017.replace("Value=7.5", "Value=N")
        result = self.parser.extract_monitoring_data(self.parser.build_message(segment))
        self.assertIsNone(result["factors"]["w01001"]["value"])


class TestHelpers(unittest.TestCase):
    """组包、整包解析与粘包切分。"""

    def setUp(self) -> None:
        self.parser = HJ212Parser()

    def test_build_message_layout(self) -> None:
        packet = self.parser.build_message(SEGMENT_2017)
        self.assertTrue(packet.startswith("##%04d" % len(SEGMENT_2017)))
        self.assertTrue(packet.endswith("\r\n"))

    def test_parse_full(self) -> None:
        packet = self.parser.build_message(SEGMENT_2017)
        info = self.parser.parse(packet)
        self.assertTrue(info["valid"])
        self.assertTrue(info["crc_ok"])
        self.assertEqual(info["length"], len(SEGMENT_2017))
        self.assertEqual(info["segment"], SEGMENT_2017)
        self.assertEqual(info["monitoring"]["count"], 3)

    def test_split_frames(self) -> None:
        a = self.parser.build_message(SEGMENT_2017)
        b = self.parser.build_message(SEGMENT_LEGACY)
        buffer = "垃圾前缀" + a + b + "##0030不完整"
        frames = self.parser.split_frames(buffer)
        self.assertEqual(frames, [a, b])

    def test_cp_raw(self) -> None:
        packet = self.parser.build_message(SEGMENT_2017)
        self.assertTrue(self.parser.cp_raw(packet).startswith("&&"))
        self.assertTrue(self.parser.cp_raw(packet).endswith("&&"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
