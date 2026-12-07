"""IOAM Extended DEX + Alternate-Marking 设备行为模拟。

实现 draft-he-bpm-ioam-dex-extensions-incorporating-am-00。
"""

from .option import ExtendedDexOption, annotate
from .ipv6 import build_ipv6_packet, parse_ipv6_packet
from .export import (
    BatchCountRecord, BatchFirstTsRecord, TimestampRecord, TraceDataRecord,
    pack_record, unpack_record,
)
from .nodes import (
    EncapsulatingNode, TransitNode, DecapsulatingNode, MarkingConfig, TraceConfig,
)
from .collector import Collector, consecutive_pairs, delay_stats
from .engine import Engine, LinkConfig, GroundTruth
from .csv_export import export_all

__all__ = [
    "ExtendedDexOption", "annotate",
    "build_ipv6_packet", "parse_ipv6_packet",
    "BatchCountRecord", "BatchFirstTsRecord", "TimestampRecord", "TraceDataRecord",
    "pack_record", "unpack_record",
    "EncapsulatingNode", "TransitNode", "DecapsulatingNode",
    "MarkingConfig", "TraceConfig",
    "Collector", "consecutive_pairs", "delay_stats",
    "Engine", "LinkConfig", "GroundTruth",
    "export_all",
]
