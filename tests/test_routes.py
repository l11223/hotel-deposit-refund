"""REST API 路由单元测试"""

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from hotel_deposit_refund.database import Database
from hotel_deposit_refund.models import (
    DepositRecord, RefundOrder,
    DEPOSIT_ACTIVE, DEPOSIT_REFUNDED,
    REFUND_REFUNDED, REFUND_FAILED,
    TICKET_PENDING,
)
from hotel_deposit_refund.payment import PaymentAdapter, PaymentGateway, RefundResult
from hotel_deposit_refund.routes import REFUND_SERVICE_KEY, setup_routes
from hotel_deposit_refund.service import RefundService


# ---- helpers ----


class MockAdapter(PaymentAdapter):
    def __init__(self, success=True, channel_refund_id="CH_REF_001",
                 error_code=None, error_msg=None):
        self._result = RefundResult(
            success=success,
            channel_refund_id=channel_refund_id if success else None,
            error_code=error_code,
            error_msg=error_msg,
        )

    async def refund(self, original_trade_no, refund_amount, refund_reason):
        return self._result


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


async def _build_app(db: Database, success=True, **adapter_kw) -> web.Application:
    gw = PaymentGateway()
    gw.register("wechat", MockAdapter(success=success, **adapter_kw))
    gw.register("alipay", MockAdapter(success=success, **adapter_kw))
    svc = RefundService(db, gw)

    app = web.Application()
    app[REFUND_SERVICE_KEY] = svc
    setup_routes(app)
    return app


@pytest.fixture
async def db():
    database = Database(":memory:")
    await database.init()
    yield database
    await database.close()


# ---- POST /api/refund ----


class TestHandleRefund:
    async def test_refund_by_room(self, db):
        await db.create_deposit(_make_deposit())
        app = await _build_app(db)
        async with TestClient(TestServer(app)) as client:
            resp = await client.post("/api/refund", json={"room_number": "301"})
            data = await resp.json()
        assert data["code"] == 0
        assert data["data"]["refund_id"].startswith("ref_")
        assert data["data"]["status"] == REFUND_REFUNDED

    async def test_refund_by_deposit_id(self, db):
        await db.create_deposit(_make_deposit())
        app = await _build_app(db)
        async with TestClient(TestServer(app)) as client:
            resp = await client.post("/api/refund", json={"deposit_id": "dep_001"})
            data = await resp.json()
        assert data["code"] == 0
        assert data["data"]["refund_id"].startswith("ref_")

    async def test_missing_params(self, db):
        app = await _build_app(db)
        async with TestClient(TestServer(app)) as client:
            resp = await client.post("/api/refund", json={})
            data = await resp.json()
        assert data["code"] == -1
        assert "room_number" in data["msg"]

    async def test_invalid_json(self, db):
        app = await _build_app(db)
        async with TestClient(TestServer(app)) as client:
            resp = await client.post(
                "/api/refund",
                data=b"not json",
                headers={"Content-Type": "application/json"},
            )
            data = await resp.json()
        assert data["code"] == -1

    async def test_deposit_not_found(self, db):
        app = await _build_app(db)
        async with TestClient(TestServer(app)) as client:
            resp = await client.post("/api/refund", json={"room_number": "999"})
            data = await resp.json()
        assert data["code"] == -1
        assert "未找到押金记录" in data["msg"]

    async def test_duplicate_refund(self, db):
        await db.create_deposit(_make_deposit(status=DEPOSIT_REFUNDED))
        existing = RefundOrder(
            refund_id="ref_existing", deposit_id="dep_001",
            refund_amount=50000, payment_channel="wechat",
            original_trade_no="WX20240101001", status=REFUND_REFUNDED,
            created_at="2024-01-02T10:00:00+08:00",
        )
        await db.create_refund_order(existing)
        app = await _build_app(db)
        async with TestClient(TestServer(app)) as client:
            resp = await client.post("/api/refund", json={"deposit_id": "dep_001"})
            data = await resp.json()
        assert data["code"] == -1
        assert "已退款" in data["msg"]
        assert data["data"]["refund_id"] == "ref_existing"

    async def test_deposit_id_takes_priority(self, db):
        """同时传 deposit_id 和 room_number 时，deposit_id 优先"""
        await db.create_deposit(_make_deposit())
        app = await _build_app(db)
        async with TestClient(TestServer(app)) as client:
            resp = await client.post("/api/refund", json={
                "deposit_id": "dep_001", "room_number": "301",
            })
            data = await resp.json()
        assert data["code"] == 0


# ---- POST /webhook/card ----


class TestHandleWebhookCard:
    async def test_success(self, db):
        await db.create_deposit(_make_deposit())
        app = await _build_app(db)
        async with TestClient(TestServer(app)) as client:
            resp = await client.post("/webhook/card", json={
                "card_id": "CARD_001", "reader_id": "READER_01",
            })
            data = await resp.json()
        assert data["code"] == 0
        assert data["data"]["refund_id"].startswith("ref_")

    async def test_missing_card_id(self, db):
        app = await _build_app(db)
        async with TestClient(TestServer(app)) as client:
            resp = await client.post("/webhook/card", json={"reader_id": "R01"})
            data = await resp.json()
        assert data["code"] == -1
        assert "card_id" in data["msg"]

    async def test_card_not_found(self, db):
        app = await _build_app(db)
        async with TestClient(TestServer(app)) as client:
            resp = await client.post("/webhook/card", json={"card_id": "UNKNOWN"})
            data = await resp.json()
        assert data["code"] == -1
        assert "未找到押金记录" in data["msg"]


# ---- GET /api/refunds ----


class TestHandleQueryRefunds:
    async def test_by_room_number(self, db):
        await db.create_deposit(_make_deposit())
        app = await _build_app(db)
        async with TestClient(TestServer(app)) as client:
            # 先退款
            await client.post("/api/refund", json={"room_number": "301"})
            resp = await client.get("/api/refunds", params={"room_number": "301"})
            data = await resp.json()
        assert data["code"] == 0
        assert len(data["data"]) == 1
        assert data["data"][0]["deposit_id"] == "dep_001"

    async def test_by_refund_id(self, db):
        await db.create_deposit(_make_deposit())
        app = await _build_app(db)
        async with TestClient(TestServer(app)) as client:
            r = await client.post("/api/refund", json={"room_number": "301"})
            refund_id = (await r.json())["data"]["refund_id"]
            resp = await client.get("/api/refunds", params={"refund_id": refund_id})
            data = await resp.json()
        assert data["code"] == 0
        assert len(data["data"]) == 1
        assert data["data"][0]["refund_id"] == refund_id

    async def test_empty_result(self, db):
        app = await _build_app(db)
        async with TestClient(TestServer(app)) as client:
            resp = await client.get("/api/refunds", params={"room_number": "999"})
            data = await resp.json()
        assert data["code"] == 0
        assert data["data"] == []

    async def test_no_params_returns_all(self, db):
        await db.create_deposit(_make_deposit())
        app = await _build_app(db)
        async with TestClient(TestServer(app)) as client:
            await client.post("/api/refund", json={"room_number": "301"})
            resp = await client.get("/api/refunds")
            data = await resp.json()
        assert data["code"] == 0
        assert len(data["data"]) >= 1


# ---- GET /api/tickets ----


class TestHandleGetTickets:
    async def test_returns_pending_tickets(self, db):
        await db.create_deposit(_make_deposit())
        app = await _build_app(db, success=False, error_msg="余额不足")
        async with TestClient(TestServer(app)) as client:
            await client.post("/api/refund", json={"room_number": "301"})
            resp = await client.get("/api/tickets")
            data = await resp.json()
        assert data["code"] == 0
        assert len(data["data"]) == 1
        assert data["data"][0]["status"] == TICKET_PENDING

    async def test_empty_when_no_failures(self, db):
        app = await _build_app(db)
        async with TestClient(TestServer(app)) as client:
            resp = await client.get("/api/tickets")
            data = await resp.json()
        assert data["code"] == 0
        assert data["data"] == []


# ---- POST /api/tickets/{ticket_id}/retry ----


class TestHandleRetryRefund:
    async def test_retry_success(self, db):
        await db.create_deposit(_make_deposit())
        # 先制造失败退款
        fail_app = await _build_app(db, success=False, error_msg="TIMEOUT")
        async with TestClient(TestServer(fail_app)) as client:
            await client.post("/api/refund", json={"room_number": "301"})
            tickets_resp = await client.get("/api/tickets")
            ticket_id = (await tickets_resp.json())["data"][0]["ticket_id"]

        # 用成功 adapter 重试
        ok_app = await _build_app(db, success=True, channel_refund_id="WX_RETRY")
        async with TestClient(TestServer(ok_app)) as client:
            resp = await client.post(f"/api/tickets/{ticket_id}/retry")
            data = await resp.json()
        assert data["code"] == 0
        assert data["data"]["refund_id"].startswith("ref_")
        assert data["data"]["status"] == REFUND_REFUNDED

    async def test_ticket_not_found(self, db):
        app = await _build_app(db)
        async with TestClient(TestServer(app)) as client:
            resp = await client.post("/api/tickets/tkt_nonexistent/retry")
            data = await resp.json()
        assert data["code"] == -1
        assert "工单不存在" in data["msg"]
