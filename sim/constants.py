"""码点与位掩码定义，对应 draft-he-bpm-ioam-dex-extensions-incorporating-am-00 第 5/11 节。"""

# IOAM Option-Type（RFC9197 注册表）。本 draft §11.1 申请新码点（TBA，建议 5）。
IOAM_TYPE_EXT_DEX = 5
IOAM_TYPE_DEX = 4  # RFC9326 的 DEX（对照用）

# Extension-Flags（draft §5）：bit 自最高有效位起编号，置 1 表示存在对应 4 字节可选字段
EXT_FLAG_FLOW_ID = 0x80  # bit0: Flow ID（RFC9326）
EXT_FLAG_SEQ_NUM = 0x40  # bit1: Sequence Number（RFC9326）
EXT_FLAG_BIT2 = 0x20     # bit2: RFC9630 已分配（本实现视为未知标志）
EXT_FLAG_BIT3 = 0x10     # bit3: RFC9630 已分配（本实现视为未知标志）
EXT_FLAG_MPN = 0x08      # bit4: Measurement Period Number（本 draft §11.2，TBA）

# Reserved 字节（draft §5）：最高 2 位用作 D/L，其余 6 位保留
D_BIT = 0x80
L_BIT = 0x40
RESERVED_MASK = 0x3F

# IOAM-Trace-Type（RFC9197 §4.4）中演示用的 bit 子集
TRACE_BIT_NODE_ID = 0x800000        # bit0:  hop_Lim/node_id
TRACE_BIT_INGRESS_IF = 0x400000     # bit1:  ingress_if_id
TRACE_BIT_EGRESS_IF = 0x100000      # bit3:  egress_if_id
TRACE_BIT_QUEUE_DEPTH = 0x040000    # bit5:  queue depth
TRACE_BIT_TRANSIT_DELAY = 0x002000  # bit10: RFC9197 未定义位，演示用（节点转发时延）

# IPv6 封装（RFC9486 表 1）：IOAM 选项在 Hop-by-Hop / Destination 头中的 Option-Type
OPT_TYPE_HBH = 0x31
OPT_TYPE_DOH = 0x11

# 扩展 DEX 选项体的最小长度（draft 图 1：Namespace-ID + Flags + Extension-Flags
# + IOAM-Trace-Type + D/L/Reserved = 8 字节），之后为可选 4 字节字段
BASE_LEN = 8
