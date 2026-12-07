"""仿真中的用户报文模型。"""

from dataclasses import dataclass, field

from .option import ExtendedDexOption


@dataclass
class Packet:
    flow: tuple          # 五元组 (src, dst, sport, dport, proto)
    index: int           # 流内包序号（仿真用）
    payload: bytes = b""
    dex: ExtendedDexOption | None = None  # 当前携带的扩展 DEX 选项（封装后 / 解封装后置空）
    wire: bytes = b""    # 封装后的完整 IPv6 字节（启用 build_wire 时）
