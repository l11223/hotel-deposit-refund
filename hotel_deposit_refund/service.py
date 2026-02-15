"""酒店押金退款模块 - 退款业务编排层"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from .database import Database
from .models import (
    RefundOrder, Ticket,
    DEPOSIT_REFUNDED, REFUND_PENDING, REFUND_PROCESSING,
    REFUND_REFUNDED, REFUND_FAILED, TICKET_PENDING, TICKET_RESOLVED,
)
from .payment import PaymentGateway


class RefundError(Exception):
    """退款业务异常，可携带额外数据（如已有退款单信息）"""

    def __init__(self, message: str, data: dict | None = None):
        super().__init__(message)
        self.data = data or {}


def _gen_refund_id() -> str:
    return f"ref_{uuid.uuid4().hex[:12]}"


def _gen_ticket_id() -> str:
    return f"tkt_{uuid.uuid4().hex[:12]}"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class RefundService:
    """退款业务编排，协调 Database 和 PaymentGateway 完成退款流程"""

    def __init__(self, db: Database, payment_gateway: PaymentGateway):
        self._db = db
        self._gw = payment_gateway

    async def initiate_refund(self, deposit_id: str) -> RefundOrder:
        """发起退款：查找押金 → 校验状态 → 创建退款单 → 调用支付网关 → 处理结果"""
        deposit = await self._db.get_deposit_by_id(deposit_id)
        if not deposit:
            raise RefundError(f"未找到押金记录: deposit_id={deposit_id}")

        if deposit.status == DEPOSIT_REFUNDED:
            existing = await self._db.get_refunds_by_deposit_id(deposit_id)
            refund_info = existing[0].refund_id if existing else None
            raise RefundError("该押金已退款", data={"refund_id": refund_info})

        refund_id = _gen_refund_id()
        order = RefundOrder(
            refund_id=refund_id,
            deposit_id=deposit.deposit_id,
            refund_amount=deposit.deposit_amount,
            payment_channel=deposit.payment_channel,
            original_trade_no=deposit.original_trade_no,
            status=REFUND_PENDING,
            created_at=_now_iso(),
        )
        await self._db.create_refund_order(order)
        await self._db.update_refund_status(refund_id, REFUND_PROCESSING)

        result = await self._gw.refund(
            channel=deposit.payment_channel,
            original_trade_no=deposit.original_trade_no,
            refund_amount=deposit.deposit_amount,
            refund_reason="退房押金退款",
        )

        await self.handle_refund_result(
            refund_id=refund_id,
            success=result.success,
            channel_refund_id=result.channel_refund_id,
            error_msg=result.error_msg,
        )

        return await self._db.get_refund_by_id(refund_id)

    async def initiate_refund_by_room(self, room_number: str) -> RefundOrder:
        """按房间号发起退款"""
        deposit = await self._db.get_deposit_by_room(room_number)
        if not deposit:
            raise RefundError(f"未找到押金记录: room_number={room_number}")
        return await self.initiate_refund(deposit.deposit_id)

    async def initiate_refund_by_card(self, card_id: str) -> RefundOrder:
        """按房卡号发起退款（读卡器触发）"""
        deposit = await self._db.get_deposit_by_card(card_id)
        if not deposit:
            raise RefundError(f"未找到押金记录: card_id={card_id}")
        return await self.initiate_refund(deposit.deposit_id)

    async def handle_refund_result(
        self,
        refund_id: str,
        success: bool,
        channel_refund_id: str | None = None,
        error_msg: str | None = None,
    ) -> None:
        """处理支付渠道返回的退款结果"""
        if success:
            await self._db.update_refund_status(
                refund_id, REFUND_REFUNDED, channel_refund_id=channel_refund_id,
            )
            order = await self._db.get_refund_by_id(refund_id)
            await self._db.update_deposit_status(order.deposit_id, DEPOSIT_REFUNDED)
        else:
            await self._db.update_refund_status(
                refund_id, REFUND_FAILED, error_msg=error_msg,
            )
            order = await self._db.get_refund_by_id(refund_id)
            deposit = await self._db.get_deposit_by_id(order.deposit_id)
            ticket = Ticket(
                ticket_id=_gen_ticket_id(),
                refund_id=refund_id,
                deposit_id=order.deposit_id,
                room_number=deposit.room_number,
                guest_name=deposit.guest_name,
                refund_amount=order.refund_amount,
                payment_channel=order.payment_channel,
                status=TICKET_PENDING,
                created_at=_now_iso(),
                error_msg=error_msg or "",
            )
            await self._db.create_ticket(ticket)

    # ---- 查询和工单处理 ----

    async def query_refunds(
        self,
        room_number: str | None = None,
        refund_id: str | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
    ) -> list[RefundOrder]:
        """查询退款记录，支持按房间号、退款单号、时间范围过滤"""
        return await self._db.query_refunds(
            room_number=room_number,
            refund_id=refund_id,
            start_time=start_time,
            end_time=end_time,
        )

    async def get_tickets(self) -> list[Ticket]:
        """获取待处理工单列表"""
        return await self._db.get_tickets(status=TICKET_PENDING)

    async def retry_refund(self, ticket_id: str) -> RefundOrder:
        """重新发起退款：校验工单 → 获取原始押金 → 创建新退款 → 更新工单状态"""
        ticket = await self._db.get_ticket_by_id(ticket_id)
        if not ticket:
            raise RefundError("工单不存在或已处理")
        if ticket.status != TICKET_PENDING:
            raise RefundError("工单不存在或已处理")

        order = await self.initiate_refund(ticket.deposit_id)
        await self._db.update_ticket_status(ticket_id, TICKET_RESOLVED)
        return order
