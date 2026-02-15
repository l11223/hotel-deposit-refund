"""酒店押金退款模块 - REST API 路由"""

from __future__ import annotations

import json
import logging

from aiohttp import web

from .service import RefundError, RefundService

logger = logging.getLogger(__name__)

REFUND_SERVICE_KEY: web.AppKey[RefundService] = web.AppKey("refund_service", t=RefundService)


def _ok(data: object) -> web.Response:
    return web.json_response({"code": 0, "data": data})


def _err(msg: str, *, data: dict | None = None) -> web.Response:
    body: dict = {"code": -1, "msg": msg}
    if data:
        body["data"] = data
    return web.json_response(body)


def _svc(request: web.Request) -> RefundService:
    return request.app[REFUND_SERVICE_KEY]


async def _read_json(request: web.Request) -> dict:
    """读取并解析 JSON body，解析失败抛 ValueError。"""
    try:
        return await request.json()
    except (json.JSONDecodeError, Exception):
        raise ValueError("请求体不是有效的 JSON")


# ---- 路由处理函数 ----


async def handle_refund(request: web.Request) -> web.Response:
    """POST /api/refund — 手动发起退款"""
    try:
        body = await _read_json(request)
    except ValueError as e:
        return _err(str(e))

    room_number = body.get("room_number")
    deposit_id = body.get("deposit_id")

    if not room_number and not deposit_id:
        return _err("room_number 或 deposit_id 至少提供一个")

    try:
        svc = _svc(request)
        if deposit_id:
            order = await svc.initiate_refund(deposit_id)
        else:
            order = await svc.initiate_refund_by_room(room_number)
        return _ok({"refund_id": order.refund_id, "status": order.status})
    except RefundError as e:
        return _err(str(e), data=e.data)
    except Exception:
        logger.exception("handle_refund 未知异常")
        return _err("服务内部错误")


async def handle_webhook_card(request: web.Request) -> web.Response:
    """POST /webhook/card — 读卡器放卡触发退款"""
    try:
        body = await _read_json(request)
    except ValueError as e:
        return _err(str(e))

    card_id = body.get("card_id")
    if not card_id:
        return _err("card_id 为必填字段")

    try:
        order = await _svc(request).initiate_refund_by_card(card_id)
        return _ok({"refund_id": order.refund_id})
    except RefundError as e:
        return _err(str(e), data=e.data)
    except Exception:
        logger.exception("handle_webhook_card 未知异常")
        return _err("服务内部错误")


async def handle_query_refunds(request: web.Request) -> web.Response:
    """GET /api/refunds — 查询退款记录"""
    try:
        params = request.query
        results = await _svc(request).query_refunds(
            room_number=params.get("room_number"),
            refund_id=params.get("refund_id"),
            start_time=params.get("start_time"),
            end_time=params.get("end_time"),
        )
        return _ok([r.to_dict() for r in results])
    except Exception:
        logger.exception("handle_query_refunds 未知异常")
        return _err("服务内部错误")


async def handle_get_tickets(request: web.Request) -> web.Response:
    """GET /api/tickets — 获取失败工单列表"""
    try:
        tickets = await _svc(request).get_tickets()
        return _ok([t.to_dict() for t in tickets])
    except Exception:
        logger.exception("handle_get_tickets 未知异常")
        return _err("服务内部错误")


async def handle_retry_refund(request: web.Request) -> web.Response:
    """POST /api/tickets/{ticket_id}/retry — 重新发起退款"""
    ticket_id = request.match_info["ticket_id"]
    try:
        order = await _svc(request).retry_refund(ticket_id)
        return _ok({"refund_id": order.refund_id, "status": order.status})
    except RefundError as e:
        return _err(str(e), data=e.data)
    except Exception:
        logger.exception("handle_retry_refund 未知异常")
        return _err("服务内部错误")


def setup_routes(app: web.Application) -> None:
    """注册所有 API 路由"""
    app.router.add_post("/api/refund", handle_refund)
    app.router.add_post("/webhook/card", handle_webhook_card)
    app.router.add_get("/api/refunds", handle_query_refunds)
    app.router.add_get("/api/tickets", handle_get_tickets)
    app.router.add_post("/api/tickets/{ticket_id}/retry", handle_retry_refund)
