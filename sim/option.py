"""Extended DEX Option-Type 编解码（draft 图 1）。

0                   1                   2                   3
0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|        Namespace-ID           |     Flags     |Extension-Flags|
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|               IOAM-Trace-Type                 |D|L| Reserved  |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                         Flow ID (Optional)                    |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                     Sequence Number  (Optional)               |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|             Measurement Period Number  (Optional)             |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
"""

import struct
from dataclasses import dataclass, field

from .constants import (
    BASE_LEN,
    D_BIT,
    EXT_FLAG_FLOW_ID,
    EXT_FLAG_MPN,
    EXT_FLAG_SEQ_NUM,
    L_BIT,
)

# Extension-Flags 位 → 字段名（draft §5：可选字段按 bit 从最高有效位起的顺序排列）
_KNOWN_FLAGS = {
    EXT_FLAG_FLOW_ID: "flow_id",
    EXT_FLAG_SEQ_NUM: "sn",
    EXT_FLAG_MPN: "mpn",
}

_FLAG_ORDER = (0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01)


@dataclass
class ExtendedDexOption:
    namespace_id: int = 0
    flags: int = 0
    trace_type: int = 0
    d: bool = False
    l: bool = False
    flow_id: int | None = None
    sn: int | None = None
    mpn: int | None = None
    unknown_fields: dict[int, bytes] = field(default_factory=dict)

    @property
    def ext_flags(self) -> int:
        v = 0
        if self.flow_id is not None:
            v |= EXT_FLAG_FLOW_ID
        if self.sn is not None:
            v |= EXT_FLAG_SEQ_NUM
        if self.mpn is not None:
            v |= EXT_FLAG_MPN
        v |= sum(self.unknown_fields)
        return v

    def _optional_values(self) -> list[tuple[int, bytes]]:
        vals = []
        for bit in _FLAG_ORDER:
            if not self.ext_flags & bit:
                continue
            if bit in _KNOWN_FLAGS:
                val = getattr(self, _KNOWN_FLAGS[bit])
                if val is None:
                    raise ValueError(f"Extension-Flags bit {bit:#04x} 置位但对应字段缺失")
                vals.append((bit, struct.pack("!I", val & 0xFFFFFFFF)))
            elif bit in self.unknown_fields:
                vals.append((bit, self.unknown_fields[bit]))
            else:
                raise ValueError(f"未知 Extension-Flags bit {bit:#04x} 置位但未提供字段值")
        return vals

    def encode(self) -> bytes:
        for bit in self.unknown_fields:
            if bit in _KNOWN_FLAGS:
                raise ValueError(f"未知字段位 {bit:#04x} 与已知字段冲突")
        head = struct.pack("!HBB", self.namespace_id & 0xFFFF, self.flags & 0xFF, self.ext_flags)
        trace = (self.trace_type & 0xFFFFFF).to_bytes(3, "big")
        # 保留位发送时必须置 0（draft §5）
        dl = (D_BIT if self.d else 0) | (L_BIT if self.l else 0)
        return head + trace + bytes([dl]) + b"".join(v for _, v in self._optional_values())

    @classmethod
    def decode(cls, data: bytes) -> "ExtendedDexOption":
        if len(data) < BASE_LEN:
            raise ValueError(f"选项体长度不足 {BASE_LEN} 字节")
        ns, flags, ext = struct.unpack("!HBB", data[:4])
        opt = cls(namespace_id=ns, flags=flags, trace_type=int.from_bytes(data[4:7], "big"))
        opt.d = bool(data[7] & D_BIT)
        opt.l = bool(data[7] & L_BIT)
        # 保留位接收时忽略（draft §5）
        off = BASE_LEN
        for bit in _FLAG_ORDER:
            if not ext & bit:
                continue
            if off + 4 > len(data):
                raise ValueError("可选字段越界（报文被截断）")
            val = data[off:off + 4]
            off += 4
            if bit in _KNOWN_FLAGS:
                setattr(opt, _KNOWN_FLAGS[bit], struct.unpack("!I", val)[0])
            else:
                # 未知标志位：忽略对应可选字段（draft §5）
                opt.unknown_fields[bit] = val
        return opt

    def __len__(self) -> int:
        return BASE_LEN + 4 * self.ext_flags.bit_count()


_FIELD_NAMES = {
    EXT_FLAG_FLOW_ID: "Flow ID",
    EXT_FLAG_SEQ_NUM: "Sequence Number",
    EXT_FLAG_MPN: "Measurement Period Number",
}


def annotate(data: bytes) -> list[str]:
    """把选项体字节按 draft 图 1 逐字段注释（演示用）。"""
    opt = ExtendedDexOption.decode(data)
    lines = [
        f"0x00-0x01  Namespace-ID        = {opt.namespace_id:#06x}",
        f"0x02       Flags               = {opt.flags:#04x}",
        f"0x03       Extension-Flags     = {opt.ext_flags:#04x}",
        f"0x04-0x06  IOAM-Trace-Type     = {opt.trace_type:#08x}",
        f"0x07       D={int(opt.d)}  L={int(opt.l)}  Reserved=0",
    ]
    off = BASE_LEN
    for bit in _FLAG_ORDER:
        if not opt.ext_flags & bit:
            continue
        name = _FIELD_NAMES.get(bit, f"Unknown(bit={bit:#04x})")
        lines.append(f"{off:04x}-{off + 3:04x}  {name:<20}= {data[off:off + 4].hex(' ')}")
        off += 4
    return lines
