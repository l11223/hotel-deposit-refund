"""Database 层单元测试"""

import pytest

from hotel_deposit_refund.database import Database
from hotel_deposit_refund.models import (
    DepositRecord, RefundOrder, Ticket,
    DEPOSIT_ACTIVE, DEPOSIT_REFUNDED,
    REFUND_PENDING, REFUND_PROCESSING, REFUND_REFUNDED, REFUND_FAILED,
    TICKET_PENDING, TICKET_RESOLVED,
)


@pytest.fixture
async def db():
    """每个测试用内存数据库，互不干扰"""
    database = Database(":memory:")
    await database.init()
    yield database
    await database.close()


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


def _make_refund(**overrides) -> RefundOrder:
    defaults = dict(
        refund_id="ref_001",
        deposit_id="dep_001",
        refund_amount=50000,
        payment_channel="wechat",
        original_trade_no="WX20240101001",
        status=REFUND_PENDING,
        created_at="2024-01-02T10:00:00+08:00",
    )
    defaults.update(overrides)
    return RefundOrder(**defaults)


def _make_ticket(**overrides) -> Ticket:
    defaults = dict(
        ticket_id="tkt_001",
        refund_id="ref_001",
        deposit_id="dep_001",
        room_number="301",
        guest_name="张三",
        refund_amount=50000,
        payment_channel="wechat",
        status=TICKET_PENDING,
        created_at="2024-01-02T10:05:00+08:00",
        error_msg="INSUFFICIENT_BALANCE",
    )
    defaults.update(overrides)
    return Ticket(**defaults)


# ---- Deposit 测试 ----


class TestDepositCRUD:
    async def test_create_and_get_by_id(self, db: Database):
        deposit = _make_deposit()
        await db.create_deposit(deposit)
        result = await db.get_deposit_by_id("dep_001")
        assert result is not None
        assert result.deposit_id == "dep_001"
        assert result.room_number == "301"
        assert result.deposit_amount == 50000

    async def test_get_by_id_not_found(self, db: Database):
        result = await db.get_deposit_by_id("nonexistent")
        assert result is None

    async def test_get_by_room(self, db: Database):
        await db.create_deposit(_make_deposit())
        result = await db.get_deposit_by_room("301")
        assert result is not None
        assert result.room_number == "301"

    async def test_get_by_room_only_active(self, db: Database):
        """已退款的押金不应被按房间号查到"""
        await db.create_deposit(_make_deposit(status=DEPOSIT_REFUNDED))
        result = await db.get_deposit_by_room("301")
        assert result is None

    async def test_get_by_room_returns_latest(self, db: Database):
        """同房间多条记录，返回最新入住的"""
        await db.create_deposit(_make_deposit(
            deposit_id="dep_old", check_in_time="2024-01-01T10:00:00+08:00",
        ))
        await db.create_deposit(_make_deposit(
            deposit_id="dep_new", check_in_time="2024-01-05T14:00:00+08:00",
        ))
        result = await db.get_deposit_by_room("301")
        assert result.deposit_id == "dep_new"

    async def test_get_by_card(self, db: Database):
        await db.create_deposit(_make_deposit())
        result = await db.get_deposit_by_card("CARD_001")
        assert result is not None
        assert result.card_id == "CARD_001"

    async def test_get_by_card_only_active(self, db: Database):
        await db.create_deposit(_make_deposit(status=DEPOSIT_REFUNDED))
        result = await db.get_deposit_by_card("CARD_001")
        assert result is None

    async def test_update_deposit_status(self, db: Database):
        await db.create_deposit(_make_deposit())
        await db.update_deposit_status("dep_001", DEPOSIT_REFUNDED)
        result = await db.get_deposit_by_id("dep_001")
        assert result.status == DEPOSIT_REFUNDED


# ---- RefundOrder 测试 ----


class TestRefundOrderCRUD:
    async def test_create_and_get(self, db: Database):
        await db.create_deposit(_make_deposit())
        order = _make_refund()
        await db.create_refund_order(order)
        result = await db.get_refund_by_id("ref_001")
        assert result is not None
        assert result.refund_id == "ref_001"
        assert result.refund_amount == 50000
        assert result.status == REFUND_PENDING

    async def test_get_refund_not_found(self, db: Database):
        result = await db.get_refund_by_id("nonexistent")
        assert result is None

    async def test_update_refund_status_to_refunded(self, db: Database):
        """更新为 refunded 时应自动填充 completed_at"""
        await db.create_deposit(_make_deposit())
        await db.create_refund_order(_make_refund())
        await db.update_refund_status(
            "ref_001", REFUND_REFUNDED, channel_refund_id="WX_REFUND_001",
        )
        result = await db.get_refund_by_id("ref_001")
        assert result.status == REFUND_REFUNDED
        assert result.channel_refund_id == "WX_REFUND_001"
        assert result.completed_at != ""

    async def test_update_refund_status_to_failed(self, db: Database):
        await db.create_deposit(_make_deposit())
        await db.create_refund_order(_make_refund())
        await db.update_refund_status(
            "ref_001", REFUND_FAILED, error_msg="INSUFFICIENT_BALANCE",
        )
        result = await db.get_refund_by_id("ref_001")
        assert result.status == REFUND_FAILED
        assert result.error_msg == "INSUFFICIENT_BALANCE"
        assert result.completed_at == ""  # 失败不填 completed_at


# ---- query_refunds 测试 ----


class TestQueryRefunds:
    async def _seed(self, db: Database):
        """插入测试数据：两个房间各一条退款"""
        await db.create_deposit(_make_deposit(deposit_id="dep_301", room_number="301"))
        await db.create_deposit(_make_deposit(
            deposit_id="dep_502", room_number="502", card_id="CARD_002",
        ))
        await db.create_refund_order(_make_refund(
            refund_id="ref_301", deposit_id="dep_301",
            created_at="2024-01-10T10:00:00+08:00",
        ))
        await db.create_refund_order(_make_refund(
            refund_id="ref_502", deposit_id="dep_502",
            created_at="2024-01-15T10:00:00+08:00",
        ))

    async def test_query_by_refund_id(self, db: Database):
        await self._seed(db)
        results = await db.query_refunds(refund_id="ref_301")
        assert len(results) == 1
        assert results[0].refund_id == "ref_301"

    async def test_query_by_refund_id_not_found(self, db: Database):
        results = await db.query_refunds(refund_id="nonexistent")
        assert results == []

    async def test_query_by_room_number(self, db: Database):
        await self._seed(db)
        results = await db.query_refunds(room_number="301")
        assert len(results) == 1
        assert results[0].refund_id == "ref_301"

    async def test_query_by_time_range(self, db: Database):
        await self._seed(db)
        results = await db.query_refunds(
            start_time="2024-01-12T00:00:00+08:00",
            end_time="2024-01-20T00:00:00+08:00",
        )
        assert len(results) == 1
        assert results[0].refund_id == "ref_502"

    async def test_query_by_room_and_time(self, db: Database):
        await self._seed(db)
        # 301 的退款在 01-10，用 01-12 开始应查不到
        results = await db.query_refunds(
            room_number="301",
            start_time="2024-01-12T00:00:00+08:00",
        )
        assert results == []

    async def test_query_all(self, db: Database):
        await self._seed(db)
        results = await db.query_refunds()
        assert len(results) == 2


# ---- Ticket 测试 ----


class TestTicketCRUD:
    async def test_create_and_get_tickets(self, db: Database):
        await db.create_deposit(_make_deposit())
        await db.create_refund_order(_make_refund())
        await db.create_ticket(_make_ticket())
        tickets = await db.get_tickets()
        assert len(tickets) == 1
        assert tickets[0].ticket_id == "tkt_001"
        assert tickets[0].error_msg == "INSUFFICIENT_BALANCE"

    async def test_get_tickets_filters_by_status(self, db: Database):
        await db.create_deposit(_make_deposit())
        await db.create_refund_order(_make_refund())
        await db.create_ticket(_make_ticket())
        await db.update_ticket_status("tkt_001", TICKET_RESOLVED)
        pending = await db.get_tickets(status=TICKET_PENDING)
        assert pending == []
        resolved = await db.get_tickets(status=TICKET_RESOLVED)
        assert len(resolved) == 1

    async def test_get_ticket_by_id(self, db: Database):
        await db.create_deposit(_make_deposit())
        await db.create_refund_order(_make_refund())
        await db.create_ticket(_make_ticket())
        ticket = await db.get_ticket_by_id("tkt_001")
        assert ticket is not None
        assert ticket.ticket_id == "tkt_001"

    async def test_get_ticket_by_id_not_found(self, db: Database):
        result = await db.get_ticket_by_id("nonexistent")
        assert result is None

    async def test_update_ticket_status(self, db: Database):
        await db.create_deposit(_make_deposit())
        await db.create_refund_order(_make_refund())
        await db.create_ticket(_make_ticket())
        await db.update_ticket_status("tkt_001", TICKET_RESOLVED)
        ticket = await db.get_ticket_by_id("tkt_001")
        assert ticket.status == TICKET_RESOLVED
