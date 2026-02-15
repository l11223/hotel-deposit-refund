"""RefundService 单元测试"""

import pytest

from hotel_deposit_refund.database import Database
from hotel_deposit_refund.models import (
    DepositRecord, RefundOrder,
    DEPOSIT_ACTIVE, DEPOSIT_REFUNDED,
    REFUND_PENDING, REFUND_PROCESSING, REFUND_REFUNDED, REFUND_FAILED,
    TICKET_PENDING,
)
from hotel_deposit_refund.payment import (
    PaymentAdapter, PaymentGateway, RefundResult,
)
from hotel_deposit_refund.service import RefundService, RefundError


# ---- Mock Adapter ----


class MockAdapter(PaymentAdapter):
    """可控的 mock 支付适配器"""

    def __init__(self, success: bool = True, channel_refund_id: str = "CH_REF_001",
                 error_code: str | None = None, error_msg: str | None = None):
        self._result = RefundResult(
            success=success,
            channel_refund_id=channel_refund_id if success else None,
            error_code=error_code,
            error_msg=error_msg,
        )

    async def refund(self, original_trade_no: str, refund_amount: int,
                     refund_reason: str) -> RefundResult:
        return self._result


# ---- Fixtures ----


def _make_deposit(**overrides) -> DepositRecord:
    defaults = dict(
        deposit_id="dep_001",
        room_number="301",
        card_id="CARD_001",
        guest_name="张三",
        deposit_amount=50000,
        payment_channel="wechat",
        original_trade_no="WX20240101001",
        check_in_time="2024-01-01T14:00:00+08:00",
        status=DEPOSIT_ACTIVE,
    )
    defaults.update(overrides)
    return DepositRecord(**defaults)


@pytest.fixture
async def db():
    database = Database(":memory:")
    await database.init()
    yield database
    await database.close()


def _build_service(db: Database, success: bool = True, **adapter_kw) -> RefundService:
    gw = PaymentGateway()
    gw.register("wechat", MockAdapter(success=success, **adapter_kw))
    gw.register("alipay", MockAdapter(success=success, **adapter_kw))
    return RefundService(db, gw)


# ---- initiate_refund 正常流程 ----


class TestInitiateRefund:
    async def test_success(self, db: Database):
        """退款成功：创建退款单 + 状态变为 refunded + deposit 变为 refunded"""
        await db.create_deposit(_make_deposit())
        svc = _build_service(db, success=True, channel_refund_id="WX_REF_001")

        order = await svc.initiate_refund("dep_001")

        assert order.status == REFUND_REFUNDED
        assert order.refund_amount == 50000
        assert order.payment_channel == "wechat"
        assert order.original_trade_no == "WX20240101001"
        assert order.channel_refund_id == "WX_REF_001"
        assert order.deposit_id == "dep_001"
        assert order.completed_at != ""

        deposit = await db.get_deposit_by_id("dep_001")
        assert deposit.status == DEPOSIT_REFUNDED

    async def test_failure_creates_ticket(self, db: Database):
        """退款失败：状态变为 failed + 自动创建工单"""
        await db.create_deposit(_make_deposit())
        svc = _build_service(db, success=False, error_code="INSUFFICIENT",
                             error_msg="余额不足")

        order = await svc.initiate_refund("dep_001")

        assert order.status == REFUND_FAILED
        assert order.error_msg == "余额不足"

        deposit = await db.get_deposit_by_id("dep_001")
        assert deposit.status == DEPOSIT_ACTIVE  # 失败不改 deposit 状态

        tickets = await db.get_tickets()
        assert len(tickets) == 1
        t = tickets[0]
        assert t.refund_id == order.refund_id
        assert t.deposit_id == "dep_001"
        assert t.room_number == "301"
        assert t.guest_name == "张三"
        assert t.refund_amount == 50000
        assert t.payment_channel == "wechat"
        assert t.error_msg == "余额不足"
        assert t.status == TICKET_PENDING

    async def test_refund_amount_equals_deposit(self, db: Database):
        """退款金额 == 押金金额"""
        await db.create_deposit(_make_deposit(deposit_amount=88800))
        svc = _build_service(db)

        order = await svc.initiate_refund("dep_001")
        assert order.refund_amount == 88800

    async def test_alipay_channel(self, db: Database):
        """支付宝渠道退款"""
        await db.create_deposit(_make_deposit(payment_channel="alipay",
                                              original_trade_no="ALI20240101001"))
        svc = _build_service(db, channel_refund_id="ALI_REF_001")

        order = await svc.initiate_refund("dep_001")
        assert order.status == REFUND_REFUNDED
        assert order.payment_channel == "alipay"


# ---- 错误场景 ----


class TestInitiateRefundErrors:
    async def test_deposit_not_found(self, db: Database):
        svc = _build_service(db)
        with pytest.raises(RefundError, match="未找到押金记录"):
            await svc.initiate_refund("nonexistent")

    async def test_deposit_already_refunded(self, db: Database):
        """已退款的押金拒绝重复退款，返回已有退款单号"""
        await db.create_deposit(_make_deposit(status=DEPOSIT_REFUNDED))
        # 模拟已有退款单
        existing = RefundOrder(
            refund_id="ref_existing",
            deposit_id="dep_001",
            refund_amount=50000,
            payment_channel="wechat",
            original_trade_no="WX20240101001",
            status=REFUND_REFUNDED,
            created_at="2024-01-02T10:00:00+08:00",
        )
        await db.create_refund_order(existing)

        svc = _build_service(db)
        with pytest.raises(RefundError, match="该押金已退款") as exc_info:
            await svc.initiate_refund("dep_001")
        assert exc_info.value.data["refund_id"] == "ref_existing"

    async def test_deposit_refunded_no_existing_order(self, db: Database):
        """deposit 状态为 refunded 但没有退款单（边界情况）"""
        await db.create_deposit(_make_deposit(status=DEPOSIT_REFUNDED))
        svc = _build_service(db)
        with pytest.raises(RefundError, match="该押金已退款") as exc_info:
            await svc.initiate_refund("dep_001")
        assert exc_info.value.data["refund_id"] is None


# ---- initiate_refund_by_room ----


class TestInitiateRefundByRoom:
    async def test_success(self, db: Database):
        await db.create_deposit(_make_deposit())
        svc = _build_service(db)

        order = await svc.initiate_refund_by_room("301")
        assert order.status == REFUND_REFUNDED
        assert order.deposit_id == "dep_001"

    async def test_room_not_found(self, db: Database):
        svc = _build_service(db)
        with pytest.raises(RefundError, match="未找到押金记录.*room_number=999"):
            await svc.initiate_refund_by_room("999")


# ---- initiate_refund_by_card ----


class TestInitiateRefundByCard:
    async def test_success(self, db: Database):
        await db.create_deposit(_make_deposit())
        svc = _build_service(db)

        order = await svc.initiate_refund_by_card("CARD_001")
        assert order.status == REFUND_REFUNDED
        assert order.deposit_id == "dep_001"

    async def test_card_not_found(self, db: Database):
        svc = _build_service(db)
        with pytest.raises(RefundError, match="未找到押金记录.*card_id=CARD_999"):
            await svc.initiate_refund_by_card("CARD_999")


# ---- handle_refund_result 直接调用 ----


class TestHandleRefundResult:
    async def test_success_updates_both(self, db: Database):
        """成功时同时更新 refund 和 deposit 状态"""
        await db.create_deposit(_make_deposit())
        order = RefundOrder(
            refund_id="ref_test",
            deposit_id="dep_001",
            refund_amount=50000,
            payment_channel="wechat",
            original_trade_no="WX20240101001",
            status=REFUND_PROCESSING,
            created_at="2024-01-02T10:00:00+08:00",
        )
        await db.create_refund_order(order)

        svc = _build_service(db)
        await svc.handle_refund_result("ref_test", success=True,
                                       channel_refund_id="WX_REF_002")

        updated = await db.get_refund_by_id("ref_test")
        assert updated.status == REFUND_REFUNDED
        assert updated.channel_refund_id == "WX_REF_002"

        deposit = await db.get_deposit_by_id("dep_001")
        assert deposit.status == DEPOSIT_REFUNDED

    async def test_failure_creates_ticket(self, db: Database):
        """失败时创建工单，不改 deposit 状态"""
        await db.create_deposit(_make_deposit())
        order = RefundOrder(
            refund_id="ref_test",
            deposit_id="dep_001",
            refund_amount=50000,
            payment_channel="wechat",
            original_trade_no="WX20240101001",
            status=REFUND_PROCESSING,
            created_at="2024-01-02T10:00:00+08:00",
        )
        await db.create_refund_order(order)

        svc = _build_service(db)
        await svc.handle_refund_result("ref_test", success=False,
                                       error_msg="SYSTEM_ERROR")

        updated = await db.get_refund_by_id("ref_test")
        assert updated.status == REFUND_FAILED

        deposit = await db.get_deposit_by_id("dep_001")
        assert deposit.status == DEPOSIT_ACTIVE

        tickets = await db.get_tickets()
        assert len(tickets) == 1
        assert tickets[0].error_msg == "SYSTEM_ERROR"


# ---- query_refunds ----


class TestQueryRefunds:
    async def test_by_room_number(self, db: Database):
        """按房间号查询退款记录"""
        await db.create_deposit(_make_deposit())
        svc = _build_service(db)
        await svc.initiate_refund("dep_001")

        results = await svc.query_refunds(room_number="301")
        assert len(results) == 1
        assert results[0].deposit_id == "dep_001"

    async def test_by_refund_id(self, db: Database):
        """按退款单号查询"""
        await db.create_deposit(_make_deposit())
        svc = _build_service(db)
        order = await svc.initiate_refund("dep_001")

        results = await svc.query_refunds(refund_id=order.refund_id)
        assert len(results) == 1
        assert results[0].refund_id == order.refund_id

    async def test_by_time_range(self, db: Database):
        """按时间范围查询"""
        await db.create_deposit(_make_deposit())
        svc = _build_service(db)
        await svc.initiate_refund("dep_001")

        results = await svc.query_refunds(
            start_time="2000-01-01T00:00:00+00:00",
            end_time="2099-12-31T23:59:59+00:00",
        )
        assert len(results) == 1

    async def test_empty_result(self, db: Database):
        """无匹配记录返回空列表"""
        svc = _build_service(db)
        results = await svc.query_refunds(room_number="999")
        assert results == []

    async def test_room_with_time_range(self, db: Database):
        """房间号 + 时间范围组合查询"""
        await db.create_deposit(_make_deposit())
        svc = _build_service(db)
        await svc.initiate_refund("dep_001")

        # 时间范围不匹配 → 空
        results = await svc.query_refunds(
            room_number="301",
            start_time="2099-01-01T00:00:00+00:00",
            end_time="2099-12-31T23:59:59+00:00",
        )
        assert results == []


# ---- get_tickets ----


class TestGetTickets:
    async def test_returns_pending_tickets(self, db: Database):
        """返回 pending 状态的工单"""
        await db.create_deposit(_make_deposit())
        svc = _build_service(db, success=False, error_msg="余额不足")
        await svc.initiate_refund("dep_001")

        tickets = await svc.get_tickets()
        assert len(tickets) == 1
        assert tickets[0].status == TICKET_PENDING
        assert tickets[0].deposit_id == "dep_001"

    async def test_empty_when_no_failures(self, db: Database):
        """无失败退款时返回空列表"""
        svc = _build_service(db)
        tickets = await svc.get_tickets()
        assert tickets == []


# ---- retry_refund ----


class TestRetryRefund:
    async def test_success(self, db: Database):
        """重试成功：创建新退款单 + 工单变为 resolved"""
        await db.create_deposit(_make_deposit())
        # 先制造一个失败退款 → 产生工单
        fail_svc = _build_service(db, success=False, error_msg="TIMEOUT")
        await fail_svc.initiate_refund("dep_001")

        tickets = await db.get_tickets()
        assert len(tickets) == 1
        ticket_id = tickets[0].ticket_id

        # 用成功的 adapter 重试
        ok_svc = _build_service(db, success=True, channel_refund_id="WX_RETRY_001")
        new_order = await ok_svc.retry_refund(ticket_id)

        assert new_order.status == REFUND_REFUNDED
        assert new_order.deposit_id == "dep_001"

        # 工单状态变为 resolved
        updated_ticket = await db.get_ticket_by_id(ticket_id)
        assert updated_ticket.status == "resolved"

    async def test_ticket_not_found(self, db: Database):
        """工单不存在"""
        svc = _build_service(db)
        with pytest.raises(RefundError, match="工单不存在或已处理"):
            await svc.retry_refund("tkt_nonexistent")

    async def test_ticket_already_resolved(self, db: Database):
        """工单已处理，拒绝重试"""
        await db.create_deposit(_make_deposit())
        fail_svc = _build_service(db, success=False, error_msg="TIMEOUT")
        await fail_svc.initiate_refund("dep_001")

        tickets = await db.get_tickets()
        ticket_id = tickets[0].ticket_id
        await db.update_ticket_status(ticket_id, "resolved")

        svc = _build_service(db)
        with pytest.raises(RefundError, match="工单不存在或已处理"):
            await svc.retry_refund(ticket_id)
