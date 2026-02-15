"""数据模型单元测试"""

from hotel_deposit_refund.models import (
    DepositRecord, RefundOrder, Ticket,
    DEPOSIT_ACTIVE, DEPOSIT_REFUNDED,
    REFUND_PENDING, REFUND_PROCESSING, REFUND_REFUNDED, REFUND_FAILED,
    TICKET_PENDING, TICKET_RESOLVED,
    CHANNEL_WECHAT, CHANNEL_ALIPAY,
)


# --- 状态常量 ---

def test_status_constants():
    assert DEPOSIT_ACTIVE == "active"
    assert DEPOSIT_REFUNDED == "refunded"
    assert REFUND_PENDING == "pending"
    assert REFUND_PROCESSING == "processing"
    assert REFUND_REFUNDED == "refunded"
    assert REFUND_FAILED == "failed"
    assert TICKET_PENDING == "pending"
    assert TICKET_RESOLVED == "resolved"
    assert CHANNEL_WECHAT == "wechat"
    assert CHANNEL_ALIPAY == "alipay"


# --- DepositRecord ---

class TestDepositRecord:
    def _make(self, **overrides):
        defaults = dict(
            deposit_id="dep_001",
            room_number="301",
            card_id="CARD_001",
            guest_name="张三",
            deposit_amount=50000,
            payment_channel=CHANNEL_WECHAT,
            original_trade_no="WX20240101001",
            check_in_time="2024-01-01T14:00:00",
            status=DEPOSIT_ACTIVE,
        )
        defaults.update(overrides)
        return DepositRecord(**defaults)

    def test_create(self):
        rec = self._make()
        assert rec.deposit_id == "dep_001"
        assert rec.deposit_amount == 50000
        assert rec.status == "active"

    def test_to_dict_keys(self):
        d = self._make().to_dict()
        expected_keys = {
            "deposit_id", "room_number", "card_id", "guest_name",
            "deposit_amount", "payment_channel", "original_trade_no",
            "check_in_time", "status",
        }
        assert set(d.keys()) == expected_keys

    def test_to_dict_values(self):
        rec = self._make(deposit_amount=1, room_number="101")
        d = rec.to_dict()
        assert d["deposit_amount"] == 1
        assert d["room_number"] == "101"

    def test_from_dict(self):
        data = self._make().to_dict()
        rec = DepositRecord.from_dict(data)
        assert rec.deposit_id == "dep_001"
        assert rec.deposit_amount == 50000

    def test_roundtrip(self):
        original = self._make()
        restored = DepositRecord.from_dict(original.to_dict())
        assert restored == original

    def test_amount_is_int(self):
        rec = self._make(deposit_amount=99999)
        assert isinstance(rec.deposit_amount, int)
        assert rec.to_dict()["deposit_amount"] == 99999


# --- RefundOrder ---

class TestRefundOrder:
    def _make(self, **overrides):
        defaults = dict(
            refund_id="ref_001",
            deposit_id="dep_001",
            refund_amount=50000,
            payment_channel=CHANNEL_ALIPAY,
            original_trade_no="ALI20240101001",
            status=REFUND_PENDING,
            created_at="2024-01-02T10:00:00",
        )
        defaults.update(overrides)
        return RefundOrder(**defaults)

    def test_create_minimal(self):
        order = self._make()
        assert order.refund_id == "ref_001"
        assert order.channel_refund_id == ""
        assert order.completed_at == ""
        assert order.error_msg == ""

    def test_create_full(self):
        order = self._make(
            channel_refund_id="CH_REF_001",
            completed_at="2024-01-02T10:05:00",
            error_msg="",
            status=REFUND_REFUNDED,
        )
        assert order.channel_refund_id == "CH_REF_001"
        assert order.status == "refunded"

    def test_to_dict_keys(self):
        d = self._make().to_dict()
        expected_keys = {
            "refund_id", "deposit_id", "refund_amount", "payment_channel",
            "original_trade_no", "channel_refund_id", "status",
            "created_at", "completed_at", "error_msg",
        }
        assert set(d.keys()) == expected_keys

    def test_from_dict(self):
        data = self._make(status=REFUND_FAILED, error_msg="余额不足").to_dict()
        order = RefundOrder.from_dict(data)
        assert order.status == "failed"
        assert order.error_msg == "余额不足"

    def test_roundtrip(self):
        original = self._make(
            channel_refund_id="WX_REF_99",
            completed_at="2024-06-01T12:00:00",
            error_msg="test",
        )
        restored = RefundOrder.from_dict(original.to_dict())
        assert restored == original

    def test_roundtrip_defaults(self):
        original = self._make()
        restored = RefundOrder.from_dict(original.to_dict())
        assert restored == original


# --- Ticket ---

class TestTicket:
    def _make(self, **overrides):
        defaults = dict(
            ticket_id="tkt_001",
            refund_id="ref_001",
            deposit_id="dep_001",
            room_number="301",
            guest_name="李四",
            refund_amount=30000,
            payment_channel=CHANNEL_WECHAT,
            status=TICKET_PENDING,
            created_at="2024-01-02T11:00:00",
        )
        defaults.update(overrides)
        return Ticket(**defaults)

    def test_create_minimal(self):
        t = self._make()
        assert t.ticket_id == "tkt_001"
        assert t.error_msg == ""

    def test_create_with_error(self):
        t = self._make(error_msg="渠道超时")
        assert t.error_msg == "渠道超时"

    def test_to_dict_keys(self):
        d = self._make().to_dict()
        expected_keys = {
            "ticket_id", "refund_id", "deposit_id", "room_number",
            "guest_name", "refund_amount", "payment_channel",
            "error_msg", "status", "created_at",
        }
        assert set(d.keys()) == expected_keys

    def test_from_dict(self):
        data = self._make(status=TICKET_RESOLVED).to_dict()
        t = Ticket.from_dict(data)
        assert t.status == "resolved"

    def test_roundtrip(self):
        original = self._make(error_msg="支付宝返回SYSTEM_ERROR")
        restored = Ticket.from_dict(original.to_dict())
        assert restored == original

    def test_roundtrip_defaults(self):
        original = self._make()
        restored = Ticket.from_dict(original.to_dict())
        assert restored == original
