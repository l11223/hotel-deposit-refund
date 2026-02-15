"""PaymentGateway 抽象层和路由 - 单元测试"""

import pytest

from hotel_deposit_refund.payment import (
    PaymentAdapter,
    PaymentGateway,
    RefundResult,
)


# ---- 测试用 mock adapter ----

class FakeAdapter(PaymentAdapter):
    """可配置返回值的 mock adapter"""

    def __init__(self, result: RefundResult):
        self._result = result

    async def refund(self, original_trade_no, refund_amount, refund_reason):
        return self._result


class RecordingAdapter(PaymentAdapter):
    """记录调用参数的 mock adapter"""

    def __init__(self):
        self.calls: list[tuple] = []

    async def refund(self, original_trade_no, refund_amount, refund_reason):
        self.calls.append((original_trade_no, refund_amount, refund_reason))
        return RefundResult(success=True, channel_refund_id="ch_001")


# ---- RefundResult 测试 ----

class TestRefundResult:
    def test_success_result(self):
        r = RefundResult(success=True, channel_refund_id="wx_123")
        assert r.success is True
        assert r.channel_refund_id == "wx_123"
        assert r.error_code is None
        assert r.error_msg is None

    def test_failure_result(self):
        r = RefundResult(success=False, error_code="FAIL", error_msg="余额不足")
        assert r.success is False
        assert r.channel_refund_id is None
        assert r.error_code == "FAIL"
        assert r.error_msg == "余额不足"

    def test_defaults(self):
        r = RefundResult(success=True)
        assert r.channel_refund_id is None
        assert r.error_code is None
        assert r.error_msg is None


# ---- PaymentGateway 测试 ----

class TestPaymentGateway:
    def setup_method(self):
        self.gw = PaymentGateway()

    async def test_unknown_channel(self):
        result = await self.gw.refund("unknown", "T001", 10000, "退房退款")
        assert result.success is False
        assert result.error_code == "UNKNOWN_CHANNEL"
        assert "unknown" in result.error_msg

    async def test_register_and_route(self):
        adapter = RecordingAdapter()
        self.gw.register("wechat", adapter)

        result = await self.gw.refund("wechat", "T001", 5000, "退房退款")
        assert result.success is True
        assert result.channel_refund_id == "ch_001"
        assert adapter.calls == [("T001", 5000, "退房退款")]

    async def test_route_to_correct_adapter(self):
        wx_result = RefundResult(success=True, channel_refund_id="wx_r1")
        ali_result = RefundResult(success=True, channel_refund_id="ali_r1")

        self.gw.register("wechat", FakeAdapter(wx_result))
        self.gw.register("alipay", FakeAdapter(ali_result))

        r1 = await self.gw.refund("wechat", "T001", 100, "退款")
        assert r1.channel_refund_id == "wx_r1"

        r2 = await self.gw.refund("alipay", "T002", 200, "退款")
        assert r2.channel_refund_id == "ali_r1"

    async def test_unregistered_channel_among_registered(self):
        self.gw.register("wechat", FakeAdapter(RefundResult(success=True)))

        result = await self.gw.refund("alipay", "T001", 100, "退款")
        assert result.success is False
        assert result.error_code == "UNKNOWN_CHANNEL"

    async def test_register_overwrites(self):
        old = FakeAdapter(RefundResult(success=True, channel_refund_id="old"))
        new = FakeAdapter(RefundResult(success=True, channel_refund_id="new"))

        self.gw.register("wechat", old)
        self.gw.register("wechat", new)

        result = await self.gw.refund("wechat", "T001", 100, "退款")
        assert result.channel_refund_id == "new"

    async def test_adapter_returns_failure(self):
        fail_result = RefundResult(
            success=False, error_code="INSUFFICIENT", error_msg="余额不足"
        )
        self.gw.register("wechat", FakeAdapter(fail_result))

        result = await self.gw.refund("wechat", "T001", 100, "退款")
        assert result.success is False
        assert result.error_code == "INSUFFICIENT"
        assert result.error_msg == "余额不足"

    async def test_refund_passes_all_params(self):
        adapter = RecordingAdapter()
        self.gw.register("alipay", adapter)

        await self.gw.refund("alipay", "TRADE_999", 88800, "客人退房")
        assert adapter.calls == [("TRADE_999", 88800, "客人退房")]


# ---- WechatPayAdapter 测试 ----

import json
from unittest.mock import MagicMock, patch

from hotel_deposit_refund.payment import WechatPayAdapter


class TestWechatPayAdapter:
    def setup_method(self):
        with patch("hotel_deposit_refund.payment.WeChatPay") as mock_cls:
            self.mock_wxpay = mock_cls.return_value
            self.adapter = WechatPayAdapter(
                mch_id="1900000001",
                private_key="-----BEGIN PRIVATE KEY-----\ntest\n-----END PRIVATE KEY-----",
                cert_serial_no="SERIAL_001",
                apiv3_key="test_apiv3_key_32bytes_long_xxx",
            )

    async def test_refund_success(self):
        resp = {"refund_id": "50300908092023010105990515100", "status": "PROCESSING"}
        self.mock_wxpay.refund.return_value = (200, json.dumps(resp))

        result = await self.adapter.refund("T20240101001", 30000, "退房退款")

        assert result.success is True
        assert result.channel_refund_id == "50300908092023010105990515100"
        self.mock_wxpay.refund.assert_called_once()
        call_kwargs = self.mock_wxpay.refund.call_args.kwargs
        assert call_kwargs["amount"]["refund"] == 30000
        assert call_kwargs["amount"]["total"] == 30000
        assert call_kwargs["transaction_id"] == "T20240101001"
        assert call_kwargs["reason"] == "退房退款"

    async def test_refund_success_dict_response(self):
        resp = {"refund_id": "wx_ref_002", "status": "SUCCESS"}
        self.mock_wxpay.refund.return_value = (200, resp)

        result = await self.adapter.refund("T002", 5000, "退款")

        assert result.success is True
        assert result.channel_refund_id == "wx_ref_002"

    async def test_refund_business_error(self):
        error = {"code": "INVALID_REQUEST", "message": "订单已全额退款"}
        self.mock_wxpay.refund.return_value = (403, json.dumps(error))

        result = await self.adapter.refund("T003", 10000, "退款")

        assert result.success is False
        assert result.error_code == "INVALID_REQUEST"
        assert result.error_msg == "订单已全额退款"

    async def test_refund_business_error_dict_response(self):
        error = {"code": "NOT_ENOUGH", "message": "余额不足"}
        self.mock_wxpay.refund.return_value = (400, error)

        result = await self.adapter.refund("T004", 10000, "退款")

        assert result.success is False
        assert result.error_code == "NOT_ENOUGH"
        assert result.error_msg == "余额不足"

    async def test_refund_timeout(self):
        from requests.exceptions import Timeout

        self.mock_wxpay.refund.side_effect = Timeout("read timed out")

        result = await self.adapter.refund("T005", 10000, "退款")

        assert result.success is False
        assert result.error_code == "TIMEOUT"

    async def test_refund_connection_error(self):
        from requests.exceptions import ConnectionError

        self.mock_wxpay.refund.side_effect = ConnectionError("Connection refused")

        result = await self.adapter.refund("T006", 10000, "退款")

        assert result.success is False
        assert result.error_code == "CONNECTION_ERROR"

    async def test_refund_non_dict_error_response(self):
        self.mock_wxpay.refund.return_value = (500, "Internal Server Error")

        result = await self.adapter.refund("T007", 10000, "退款")

        assert result.success is False
        assert result.error_code == "UNKNOWN"

    async def test_refund_generates_unique_out_refund_no(self):
        self.mock_wxpay.refund.return_value = (200, json.dumps({"refund_id": "r1"}))
        await self.adapter.refund("T008", 100, "退款")

        first_no = self.mock_wxpay.refund.call_args.kwargs["out_refund_no"]

        self.mock_wxpay.refund.return_value = (200, json.dumps({"refund_id": "r2"}))
        await self.adapter.refund("T009", 200, "退款")

        second_no = self.mock_wxpay.refund.call_args.kwargs["out_refund_no"]
        assert first_no != second_no


# ---- AlipayAdapter 测试 ----

import socket

from alipay.aop.api.exception.Exception import RequestException, ResponseException

from hotel_deposit_refund.payment import AlipayAdapter


class TestAlipayAdapter:
    def setup_method(self):
        with patch("hotel_deposit_refund.payment.DefaultAlipayClient") as mock_cls:
            self.mock_client = mock_cls.return_value
            self.adapter = AlipayAdapter(
                app_id="2021000000000001",
                private_key="test_private_key",
                alipay_public_key="test_alipay_public_key",
            )

    async def test_refund_success(self):
        self.mock_client.execute.return_value = (
            '{"code":"10000","msg":"Success","trade_no":"2024010100001",'
            '"refund_fee":"300.00","fund_change":"Y"}'
        )

        result = await self.adapter.refund("2024010100001", 30000, "退房退款")

        assert result.success is True
        assert result.channel_refund_id == "2024010100001"
        self.mock_client.execute.assert_called_once()

    async def test_refund_business_error(self):
        self.mock_client.execute.return_value = (
            '{"code":"40004","msg":"Business Failed",'
            '"sub_code":"ACQ.TRADE_NOT_EXIST","sub_msg":"交易不存在"}'
        )

        result = await self.adapter.refund("INVALID_TRADE", 10000, "退款")

        assert result.success is False
        assert result.error_code == "ACQ.TRADE_NOT_EXIST"
        assert result.error_msg == "交易不存在"

    async def test_refund_timeout_socket(self):
        self.mock_client.execute.side_effect = socket.timeout("timed out")

        result = await self.adapter.refund("T001", 10000, "退款")

        assert result.success is False
        assert result.error_code == "TIMEOUT"

    async def test_refund_timeout_in_request_exception(self):
        self.mock_client.execute.side_effect = RequestException(
            "post connect failed. timed out"
        )

        result = await self.adapter.refund("T002", 10000, "退款")

        assert result.success is False
        assert result.error_code == "TIMEOUT"

    async def test_refund_connection_error(self):
        self.mock_client.execute.side_effect = RequestException(
            "post connect failed. Connection refused"
        )

        result = await self.adapter.refund("T003", 10000, "退款")

        assert result.success is False
        assert result.error_code == "CONNECTION_ERROR"

    async def test_refund_response_exception(self):
        self.mock_client.execute.side_effect = ResponseException(
            "invalid http status 502"
        )

        result = await self.adapter.refund("T004", 10000, "退款")

        assert result.success is False
        assert result.error_code == "CONNECTION_ERROR"

    async def test_refund_empty_response(self):
        self.mock_client.execute.return_value = None

        result = await self.adapter.refund("T005", 10000, "退款")

        assert result.success is False
        assert result.error_code == "EMPTY_RESPONSE"

    async def test_refund_amount_conversion(self):
        """分→元转换：30000分 = 300.00元，1分 = 0.01元"""
        self.mock_client.execute.return_value = (
            '{"code":"10000","msg":"Success","trade_no":"T_OK"}'
        )

        await self.adapter.refund("T006", 30000, "退款")

        call_args = self.mock_client.execute.call_args
        request = call_args[0][0]
        model = request.biz_model
        assert model.refund_amount == "300.00"

        await self.adapter.refund("T007", 1, "退款")
        call_args = self.mock_client.execute.call_args
        request = call_args[0][0]
        model = request.biz_model
        assert model.refund_amount == "0.01"

    async def test_refund_passes_trade_no_and_reason(self):
        self.mock_client.execute.return_value = (
            '{"code":"10000","msg":"Success","trade_no":"T_OK"}'
        )

        await self.adapter.refund("TRADE_12345", 5000, "客人退房")

        call_args = self.mock_client.execute.call_args
        request = call_args[0][0]
        model = request.biz_model
        assert model.trade_no == "TRADE_12345"
        assert model.refund_reason == "客人退房"

    async def test_refund_generates_unique_out_request_no(self):
        self.mock_client.execute.return_value = (
            '{"code":"10000","msg":"Success","trade_no":"T_OK"}'
        )

        await self.adapter.refund("T008", 100, "退款")
        req1 = self.mock_client.execute.call_args[0][0]

        await self.adapter.refund("T009", 200, "退款")
        req2 = self.mock_client.execute.call_args[0][0]

        assert req1.biz_model.out_request_no != req2.biz_model.out_request_no
