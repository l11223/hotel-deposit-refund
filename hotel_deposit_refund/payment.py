"""酒店押金退款模块 - 支付网关抽象层"""

from __future__ import annotations

import asyncio
import json
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass

import socket

from alipay.aop.api.AlipayClientConfig import AlipayClientConfig
from alipay.aop.api.DefaultAlipayClient import DefaultAlipayClient
from alipay.aop.api.domain.AlipayTradeRefundModel import AlipayTradeRefundModel
from alipay.aop.api.exception.Exception import RequestException, ResponseException
from alipay.aop.api.request.AlipayTradeRefundRequest import AlipayTradeRefundRequest
from alipay.aop.api.response.AlipayTradeRefundResponse import AlipayTradeRefundResponse
from requests.exceptions import ConnectionError as RequestsConnectionError
from requests.exceptions import Timeout as RequestsTimeout
from wechatpayv3 import WeChatPay, WeChatPayType


@dataclass
class RefundResult:
    """退款结果，统一封装各支付渠道的返回"""
    success: bool
    channel_refund_id: str | None = None
    error_code: str | None = None
    error_msg: str | None = None


class PaymentAdapter(ABC):
    """支付渠道适配器抽象基类"""

    @abstractmethod
    async def refund(
        self, original_trade_no: str, refund_amount: int, refund_reason: str
    ) -> RefundResult:
        """发起退款，金额单位：分"""
        ...


class PaymentGateway:
    """支付网关，按 channel 路由到对应的 PaymentAdapter"""

    def __init__(self):
        self._adapters: dict[str, PaymentAdapter] = {}

    def register(self, channel: str, adapter: PaymentAdapter):
        """注册支付渠道适配器"""
        self._adapters[channel] = adapter

    async def refund(
        self,
        channel: str,
        original_trade_no: str,
        refund_amount: int,
        refund_reason: str,
    ) -> RefundResult:
        """发起退款，路由到对应渠道的 adapter"""
        adapter = self._adapters.get(channel)
        if not adapter:
            return RefundResult(
                success=False,
                error_code="UNKNOWN_CHANNEL",
                error_msg=f"不支持的支付渠道: {channel}",
            )
        return await adapter.refund(original_trade_no, refund_amount, refund_reason)


class WechatPayAdapter(PaymentAdapter):
    """微信支付 v3 退款适配器"""

    def __init__(
        self,
        mch_id: str,
        private_key: str,
        cert_serial_no: str,
        apiv3_key: str,
        appid: str = "",
        notify_url: str | None = None,
    ):
        self._wxpay = WeChatPay(
            wechatpay_type=WeChatPayType.NATIVE,
            mchid=mch_id,
            private_key=private_key,
            cert_serial_no=cert_serial_no,
            apiv3_key=apiv3_key,
            appid=appid,
            notify_url=notify_url,
        )

    async def refund(
        self, original_trade_no: str, refund_amount: int, refund_reason: str
    ) -> RefundResult:
        out_refund_no = uuid.uuid4().hex
        try:
            code, message = await asyncio.to_thread(
                self._wxpay.refund,
                out_refund_no=out_refund_no,
                amount={"refund": refund_amount, "total": refund_amount, "currency": "CNY"},
                transaction_id=original_trade_no,
                reason=refund_reason,
            )
        except RequestsTimeout:
            return RefundResult(
                success=False, error_code="TIMEOUT", error_msg="微信支付请求超时"
            )
        except (RequestsConnectionError, OSError):
            return RefundResult(
                success=False, error_code="CONNECTION_ERROR", error_msg="连接微信支付失败"
            )

        if isinstance(message, str):
            try:
                data = json.loads(message)
            except (json.JSONDecodeError, ValueError):
                data = message
        else:
            data = message

        if code == 200:
            refund_id = data.get("refund_id", out_refund_no) if isinstance(data, dict) else out_refund_no
            return RefundResult(success=True, channel_refund_id=refund_id)

        error_code = data.get("code", "UNKNOWN") if isinstance(data, dict) else "UNKNOWN"
        error_msg = data.get("message", str(message)) if isinstance(data, dict) else str(message)
        return RefundResult(success=False, error_code=error_code, error_msg=error_msg)


class AlipayAdapter(PaymentAdapter):
    """支付宝退款适配器"""

    def __init__(
        self,
        app_id: str,
        private_key: str,
        alipay_public_key: str,
        server_url: str = "https://openapi.alipay.com/gateway.do",
    ):
        config = AlipayClientConfig()
        config.server_url = server_url
        config.app_id = app_id
        config.app_private_key = private_key
        config.alipay_public_key = alipay_public_key
        self._client = DefaultAlipayClient(alipay_client_config=config)

    async def refund(
        self, original_trade_no: str, refund_amount: int, refund_reason: str
    ) -> RefundResult:
        model = AlipayTradeRefundModel()
        model.trade_no = original_trade_no
        model.refund_amount = f"{refund_amount / 100:.2f}"
        model.refund_reason = refund_reason
        model.out_request_no = uuid.uuid4().hex

        request = AlipayTradeRefundRequest(biz_model=model)

        try:
            response_content = await asyncio.to_thread(
                self._client.execute, request
            )
        except socket.timeout:
            return RefundResult(
                success=False, error_code="TIMEOUT", error_msg="支付宝请求超时"
            )
        except RequestException as e:
            err = str(e).lower()
            if "timed out" in err or "timeout" in err:
                return RefundResult(
                    success=False, error_code="TIMEOUT", error_msg="支付宝请求超时"
                )
            return RefundResult(
                success=False,
                error_code="CONNECTION_ERROR",
                error_msg=f"连接支付宝失败: {e}",
            )
        except (ResponseException, OSError):
            return RefundResult(
                success=False,
                error_code="CONNECTION_ERROR",
                error_msg="连接支付宝失败",
            )

        if not response_content:
            return RefundResult(
                success=False, error_code="EMPTY_RESPONSE", error_msg="支付宝返回为空"
            )

        response = AlipayTradeRefundResponse()
        response.parse_response_content(response_content)

        if response.is_success():
            return RefundResult(
                success=True, channel_refund_id=response.trade_no
            )

        return RefundResult(
            success=False,
            error_code=response.sub_code or response.code or "UNKNOWN",
            error_msg=response.sub_msg or response.msg or "未知错误",
        )
