"""tests for hotel_deposit_refund.app — 应用工厂和启动配置"""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest
from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase, TestClient, TestServer

from hotel_deposit_refund.app import (
    _NoopAdapter,
    _build_alipay_adapter,
    _build_wechat_adapter,
    _read_file,
    create_app,
)
from hotel_deposit_refund.routes import REFUND_SERVICE_KEY
from hotel_deposit_refund.service import RefundService


# ---- _NoopAdapter ----


async def test_noop_adapter_returns_not_configured():
    adapter = _NoopAdapter("wechat")
    result = await adapter.refund("trade_001", 10000, "退房退款")
    assert result.success is False
    assert result.error_code == "NOT_CONFIGURED"
    assert "wechat" in result.error_msg


async def test_noop_adapter_channel_name_in_msg():
    adapter = _NoopAdapter("alipay")
    result = await adapter.refund("t", 1, "r")
    assert "alipay" in result.error_msg


# ---- _read_file ----


def test_read_file_none_path():
    assert _read_file(None) is None


def test_read_file_empty_path():
    assert _read_file("") is None


def test_read_file_nonexistent():
    assert _read_file("/tmp/__nonexistent_key_file__") is None


def test_read_file_valid(tmp_path):
    p = tmp_path / "key.pem"
    p.write_text("  secret_key_content  \n")
    assert _read_file(str(p)) == "secret_key_content"


# ---- _build_wechat_adapter / _build_alipay_adapter ----


def test_build_wechat_no_env():
    with patch.dict(os.environ, {}, clear=True):
        assert _build_wechat_adapter() is None


def test_build_wechat_missing_key_file(tmp_path):
    env = {
        "WECHAT_MCH_ID": "123",
        "WECHAT_PRIVATE_KEY_PATH": str(tmp_path / "no_such_file"),
        "WECHAT_CERT_SERIAL_NO": "serial",
        "WECHAT_APIV3_KEY": "v3key",
    }
    with patch.dict(os.environ, env, clear=True):
        assert _build_wechat_adapter() is None


def test_build_alipay_no_env():
    with patch.dict(os.environ, {}, clear=True):
        assert _build_alipay_adapter() is None


def test_build_alipay_missing_key_file(tmp_path):
    env = {
        "ALIPAY_APP_ID": "app123",
        "ALIPAY_PRIVATE_KEY_PATH": str(tmp_path / "no_priv"),
        "ALIPAY_PUBLIC_KEY_PATH": str(tmp_path / "no_pub"),
    }
    with patch.dict(os.environ, env, clear=True):
        assert _build_alipay_adapter() is None


# ---- create_app ----


async def test_create_app_default():
    """无支付配置时 create_app 应正常返回 app，使用内存数据库。"""
    env = {"DB_PATH": ":memory:"}
    with patch.dict(os.environ, env, clear=True):
        app = await create_app()

    assert isinstance(app, web.Application)
    assert REFUND_SERVICE_KEY in app
    assert isinstance(app[REFUND_SERVICE_KEY], RefundService)

    # cleanup
    await app.cleanup()


async def test_create_app_routes_registered():
    """create_app 应注册所有 API 路由。"""
    env = {"DB_PATH": ":memory:"}
    with patch.dict(os.environ, env, clear=True):
        app = await create_app()

    routes = [r.resource.canonical for r in app.router.routes() if hasattr(r.resource, "canonical")]
    assert "/api/refund" in routes
    assert "/webhook/card" in routes
    assert "/api/refunds" in routes
    assert "/api/tickets" in routes
    assert "/api/tickets/{ticket_id}/retry" in routes

    await app.cleanup()


async def test_create_app_noop_adapters_work():
    """无支付配置时，退款应返回 NOT_CONFIGURED 错误。"""
    env = {"DB_PATH": ":memory:"}
    with patch.dict(os.environ, env, clear=True):
        app = await create_app()

    svc: RefundService = app[REFUND_SERVICE_KEY]
    # 直接调用 gateway 验证 noop adapter
    result = await svc._gw.refund("wechat", "trade_001", 10000, "退款")
    assert result.success is False
    assert result.error_code == "NOT_CONFIGURED"

    result = await svc._gw.refund("alipay", "trade_002", 5000, "退款")
    assert result.success is False
    assert result.error_code == "NOT_CONFIGURED"

    await app.cleanup()


async def test_create_app_static_route():
    """static 目录存在时应注册静态路由。"""
    env = {"DB_PATH": ":memory:"}
    with patch.dict(os.environ, env, clear=True):
        app = await create_app()

    # 检查是否有 /static/ 前缀的资源
    has_static = any(
        hasattr(r.resource, "canonical") and r.resource.canonical.startswith("/static")
        for r in app.router.routes()
    )
    assert has_static

    await app.cleanup()


async def test_create_app_cleanup_closes_db():
    """cleanup 应关闭数据库连接。"""
    env = {"DB_PATH": ":memory:"}
    with patch.dict(os.environ, env, clear=True):
        app = await create_app()

    svc: RefundService = app[REFUND_SERVICE_KEY]
    db = svc._db
    assert db._conn is not None

    # 直接调用注册的 on_cleanup handler 验证数据库关闭
    for handler in app.on_cleanup:
        await handler(app)
    assert db._conn is None
