"""IPv6 封装/解析：扩展 DEX 选项按 RFC9486 放入 Hop-by-Hop 或 Destination 选项头。

RFC9486 图 1 的选项格式：
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|  Option-Type  |  Opt Data Len |   Reserved    | IOAM Opt-Type |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                        Option Data ...                        |
其中 Opt Data Len 不含前 2 字节；本 draft 的 IOAM Type 码点为 TBA（模拟取 5）。
"""

import ipaddress
import struct

from .constants import IOAM_TYPE_EXT_DEX, OPT_TYPE_DOH, OPT_TYPE_HBH
from .option import ExtendedDexOption

NEXT_HDR_TCP = 6
NEXT_HDR_HBH = 0
NEXT_HDR_DOH = 60


def build_option_block(opt: ExtendedDexOption, opt_type: int = OPT_TYPE_HBH) -> bytes:
    body = opt.encode()
    return struct.pack("!BBBB", opt_type, 2 + len(body), 0, IOAM_TYPE_EXT_DEX) + body


def _pad_ext_header(option: bytes) -> bytes:
    # 扩展头总长 = 2（Next Header + Hdr Ext Len）+ 选项，必须为 8 的倍数（RFC8200）
    pad = (-(2 + len(option))) % 8
    if pad == 1:
        return option + b"\x00"
    if pad > 1:
        return option + b"\x01" + bytes([pad - 2]) + b"\x00" * (pad - 2)
    return option


def build_ipv6_packet(src: str, dst: str, payload: bytes, opt: ExtendedDexOption,
                      in_hbh: bool = True) -> bytes:
    option = _pad_ext_header(build_option_block(opt, OPT_TYPE_HBH if in_hbh else OPT_TYPE_DOH))
    hdr_ext_len = ((2 + len(option)) // 8) - 1
    ext = bytes([NEXT_HDR_TCP, hdr_ext_len]) + option
    base = struct.pack(
        "!IHBB",
        6 << 28,
        len(ext) + len(payload),
        NEXT_HDR_HBH if in_hbh else NEXT_HDR_DOH,
        64,
    )
    return base + ipaddress.ip_address(src).packed + ipaddress.ip_address(dst).packed + ext + payload


def _parse_options(blob: bytes) -> ExtendedDexOption | None:
    i = 0
    while i < len(blob):
        t = blob[i]
        if t == 0:  # Pad1
            i += 1
            continue
        if i + 1 >= len(blob):
            return None
        opt_len = blob[i + 1]
        if t in (OPT_TYPE_HBH, OPT_TYPE_DOH) and opt_len >= 2 and blob[i + 3] == IOAM_TYPE_EXT_DEX:
            return ExtendedDexOption.decode(blob[i + 4:i + 2 + opt_len])
        i += 2 + opt_len
    return None


def parse_ipv6_packet(data: bytes) -> tuple[dict, bytes, ExtendedDexOption | None]:
    """返回 (元信息, payload, 扩展 DEX 选项)。仅支持 HbH(0)/DOH(60) 扩展头链（演示用）。"""
    if len(data) < 40 or data[0] >> 4 != 6:
        raise ValueError("不是合法的 IPv6 报文")
    payload_len = int.from_bytes(data[4:6], "big")
    next_hdr = data[6]
    hop_limit = data[7]
    src = str(ipaddress.IPv6Address(data[8:24]))
    dst = str(ipaddress.IPv6Address(data[24:40]))
    off, end = 40, 40 + payload_len
    dex = None
    while next_hdr in (NEXT_HDR_HBH, NEXT_HDR_DOH):
        if off + 2 > end:
            break
        nx = data[off]
        hlen = (data[off + 1] + 1) * 8
        if next_hdr in (NEXT_HDR_HBH, NEXT_HDR_DOH):
            dex = _parse_options(data[off + 2:off + hlen])
        next_hdr, off = nx, off + hlen
    info = {"src": src, "dst": dst, "next_header": next_hdr, "hop_limit": hop_limit}
    return info, data[off:end], dex
