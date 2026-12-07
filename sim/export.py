"""DEX 导出记录（"后卡"）。

导出格式在 RFC9326 中明确不在范围之内，本模拟自定义一套紧凑的二进制记录，
字段内容对应 draft §6.1（批次计数）与 §6.2（时间戳）：
  * 批次计数记录：Flow ID + MPN + 颜色(L) + 计数（draft §6.1）
  * 时延时间戳记录：Flow ID + MPN + SN + 时间戳（draft §6.2 双重标记）
  * 批次首包时间戳：单标记时延方法（draft §6.2）
  * 跟踪数据记录：对应 IOAM-Trace-Type 置位的数据字段（RFC9197 子集）
"""

import struct
from dataclasses import dataclass

REC_BATCH_COUNT = 1
REC_TIMESTAMP = 2
REC_BATCH_FIRST_TS = 3
REC_TRACE_DATA = 4


@dataclass
class BatchCountRecord:
    node_id: int
    flow_id: int
    mpn: int
    color: int   # 该批次的 L 位取值
    count: int

    def to_dict(self):
        return {"type": "batch_count", **self.__dict__}


@dataclass
class TimestampRecord:
    node_id: int
    flow_id: int
    mpn: int
    sn: int
    ts_us: float

    def to_dict(self):
        return {"type": "timestamp", **self.__dict__}


@dataclass
class BatchFirstTsRecord:
    node_id: int
    flow_id: int
    mpn: int
    color: int
    ts_us: float

    def to_dict(self):
        return {"type": "batch_first_ts", **self.__dict__}


@dataclass
class TraceDataRecord:
    node_id: int
    flow_id: int
    sn: int
    ts_us: float
    ingress_if: int = 0
    egress_if: int = 0
    queue_depth: int = 0
    transit_delay_us: float = 0.0

    def to_dict(self):
        return {"type": "trace_data", **self.__dict__}


def pack_record(rec) -> bytes:
    if isinstance(rec, BatchCountRecord):
        return struct.pack("!BIIIBI", REC_BATCH_COUNT, rec.node_id, rec.flow_id, rec.mpn,
                           rec.color, rec.count)
    if isinstance(rec, TimestampRecord):
        return struct.pack("!BIIIId", REC_TIMESTAMP, rec.node_id, rec.flow_id, rec.mpn,
                           rec.sn, rec.ts_us)
    if isinstance(rec, BatchFirstTsRecord):
        return struct.pack("!BIIIBd", REC_BATCH_FIRST_TS, rec.node_id, rec.flow_id, rec.mpn,
                           rec.color, rec.ts_us)
    if isinstance(rec, TraceDataRecord):
        return struct.pack("!BIIIdHHIf", REC_TRACE_DATA, rec.node_id, rec.flow_id, rec.sn,
                           rec.ts_us, rec.ingress_if, rec.egress_if, rec.queue_depth,
                           rec.transit_delay_us)
    raise TypeError(f"未知记录类型: {type(rec)}")


def unpack_record(data: bytes):
    rtype = data[0]
    if rtype == REC_BATCH_COUNT:
        _, node, fid, mpn, color, count = struct.unpack("!BIIIBI", data)
        return BatchCountRecord(node, fid, mpn, color, count)
    if rtype == REC_TIMESTAMP:
        _, node, fid, mpn, sn, ts = struct.unpack("!BIIIId", data)
        return TimestampRecord(node, fid, mpn, sn, ts)
    if rtype == REC_BATCH_FIRST_TS:
        _, node, fid, mpn, color, ts = struct.unpack("!BIIIBd", data)
        return BatchFirstTsRecord(node, fid, mpn, color, ts)
    if rtype == REC_TRACE_DATA:
        _, node, fid, sn, ts, ing, egr, qd, td = struct.unpack("!BIIIdHHIf", data)
        return TraceDataRecord(node, fid, sn, ts, ing, egr, qd, td)
    raise ValueError(f"未知记录类型: {rtype}")
