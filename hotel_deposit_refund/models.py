"""酒店押金退款模块 - 数据模型定义"""

from dataclasses import dataclass, asdict

# DepositRecord 状态常量
DEPOSIT_ACTIVE = "active"
DEPOSIT_REFUNDED = "refunded"

# RefundOrder 状态常量
REFUND_PENDING = "pending"
REFUND_PROCESSING = "processing"
REFUND_REFUNDED = "refunded"
REFUND_FAILED = "failed"

# Ticket 状态常量
TICKET_PENDING = "pending"
TICKET_RESOLVED = "resolved"

# 支付渠道常量
CHANNEL_WECHAT = "wechat"
CHANNEL_ALIPAY = "alipay"


@dataclass
class DepositRecord:
    """押金记录"""
    deposit_id: str
    room_number: str
    card_id: str
    guest_name: str
    deposit_amount: int  # 单位：分
    payment_channel: str  # wechat / alipay
    original_trade_no: str
    check_in_time: str  # ISO8601
    status: str  # active / refunded

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "DepositRecord":
        return cls(**data)


@dataclass
class RefundOrder:
    """退款订单"""
    refund_id: str
    deposit_id: str
    refund_amount: int  # 单位：分
    payment_channel: str
    original_trade_no: str
    status: str  # pending / processing / refunded / failed
    created_at: str  # ISO8601
    channel_refund_id: str = ""
    completed_at: str = ""
    error_msg: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "RefundOrder":
        return cls(**data)


@dataclass
class Ticket:
    """人工处理工单"""
    ticket_id: str
    refund_id: str
    deposit_id: str
    room_number: str
    guest_name: str
    refund_amount: int  # 单位：分
    payment_channel: str
    status: str  # pending / resolved
    created_at: str  # ISO8601
    error_msg: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Ticket":
        return cls(**data)
