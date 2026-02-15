"""酒店押金退款模块 - 应用入口和启动配置"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from aiohttp import web

from .database import Database
from .payment import AlipayAdapter, PaymentAdapter, PaymentGateway, RefundResult, WechatPayAdapter
from .routes import REFUND_SERVICE_KEY, setup_routes
from .service import RefundService

logger = logging.getLogger(__name__)


class _NoopAdapter(PaymentAdapter):
    """占位适配器，支付配置缺失时使用，调用即返回配置错误。"""

    def __init__(self, channel: str):
        self._channel = channel

    async def refund(
        self, original_trade_no: str, refund_amount: int, refund_reason: str
    ) -> RefundResult:
        return RefundResult(
            success=False,
            error_code="NOT_CONFIGURED",
            error_msg=f"{self._channel} 支付未配置，请设置相关环境变量",
        )


def _read_file(path: str | None) -> str | None:
    """读取文件内容，路径为空或文件不存在时返回 None。"""
    if not path:
        return None
    try:
        return Path(path).read_text().strip()
    except (FileNotFoundError, PermissionError, OSError) as e:
        logger.warning("读取文件失败 %s: %s", path, e)
        return None


def _build_wechat_adapter() -> PaymentAdapter | None:
    """尝试从环境变量构建微信支付适配器，配置不全返回 None。"""
    mch_id = os.environ.get("WECHAT_MCH_ID")
    key_path = os.environ.get("WECHAT_PRIVATE_KEY_PATH")
    cert_serial = os.environ.get("WECHAT_CERT_SERIAL_NO")
    apiv3_key = os.environ.get("WECHAT_APIV3_KEY")
    appid = os.environ.get("WECHAT_APPID", "")

    if not all([mch_id, key_path, cert_serial, apiv3_key]):
        return None

    private_key = _read_file(key_path)
    if not private_key:
        return None

    return WechatPayAdapter(
        mch_id=mch_id,
        private_key=private_key,
        cert_serial_no=cert_serial,
        apiv3_key=apiv3_key,
        appid=appid,
    )


def _build_alipay_adapter() -> PaymentAdapter | None:
    """尝试从环境变量构建支付宝适配器，配置不全返回 None。"""
    app_id = os.environ.get("ALIPAY_APP_ID")
    priv_path = os.environ.get("ALIPAY_PRIVATE_KEY_PATH")
    pub_path = os.environ.get("ALIPAY_PUBLIC_KEY_PATH")

    if not all([app_id, priv_path, pub_path]):
        return None

    private_key = _read_file(priv_path)
    public_key = _read_file(pub_path)
    if not private_key or not public_key:
        return None

    return AlipayAdapter(
        app_id=app_id,
        private_key=private_key,
        alipay_public_key=public_key,
    )


async def create_app() -> web.Application:
    """应用工厂：初始化所有组件并返回 aiohttp Application。"""
    app = web.Application()

    # 数据库
    db_path = os.environ.get("DB_PATH", "deposit_refund.db")
    db = Database(db_path)
    await db.init()

    # 支付网关
    gateway = PaymentGateway()

    wechat = _build_wechat_adapter()
    if wechat:
        gateway.register("wechat", wechat)
        logger.info("微信支付适配器已注册")
    else:
        gateway.register("wechat", _NoopAdapter("wechat"))
        logger.warning("微信支付未配置，使用占位适配器")

    alipay = _build_alipay_adapter()
    if alipay:
        gateway.register("alipay", alipay)
        logger.info("支付宝适配器已注册")
    else:
        gateway.register("alipay", _NoopAdapter("alipay"))
        logger.warning("支付宝未配置，使用占位适配器")

    # 业务层
    svc = RefundService(db, gateway)
    app[REFUND_SERVICE_KEY] = svc

    # 路由
    setup_routes(app)

    # 静态文件
    static_dir = Path(__file__).parent / "static"
    if static_dir.is_dir():
        app.router.add_static("/static/", static_dir, show_index=False)

    # shutdown 时关闭数据库
    async def _on_cleanup(_app: web.Application) -> None:
        await db.close()

    app.on_cleanup.append(_on_cleanup)

    return app
