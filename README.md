# 🏨 酒店前台押金退款系统

酒店前台押金退款模块，处理客人退房时的押金原路退回。支持微信支付和支付宝两种渠道，支持读卡器自动触发和手动触发两种退房方式，退款失败时自动生成工单转人工处理。

## 功能

- 退房退款：输入房间号或刷房卡，一键发起押金原路退款
- 多渠道支付：对接微信支付 v3 和支付宝退款 API
- 失败工单：退款失败自动生成工单，支持一键重试
- 退款查询：按房间号、退款单号、时间范围查询退款记录
- Web 管理页面：浏览器直接操作，支持亮/暗主题

## 技术栈

- Python 3.10+ / aiohttp / SQLite (aiosqlite)
- 微信支付 SDK (wechatpayv3) / 支付宝 SDK (alipay-sdk-python)
- pytest + hypothesis (属性测试)

## 快速开始

```bash
# 安装依赖
pip install -r requirements.txt

# 启动服务
python -m hotel_deposit_refund

# 访问管理页面
# http://localhost:8080/static/index.html
```

## 环境变量

支付渠道需要配置对应的密钥，未配置时使用 NoopAdapter 占位（退款会返回"未配置"错误）。

| 变量 | 说明 |
|------|------|
| `WECHAT_MCHID` | 微信商户号 |
| `WECHAT_SERIAL_NO` | 微信证书序列号 |
| `WECHAT_PRIVATE_KEY_PATH` | 微信商户私钥文件路径 |
| `WECHAT_APIV3_KEY` | 微信 APIv3 密钥 |
| `ALIPAY_APP_ID` | 支付宝应用 ID |
| `ALIPAY_PRIVATE_KEY_PATH` | 支付宝应用私钥文件路径 |
| `ALIPAY_PUBLIC_KEY_PATH` | 支付宝公钥文件路径 |
| `HOST` | 监听地址（默认 0.0.0.0） |
| `PORT` | 监听端口（默认 8080） |

## API

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/refund` | 发起退款（room_number 或 deposit_id） |
| POST | `/webhook/card` | 读卡器回调（card_id） |
| GET | `/api/refunds` | 查询退款记录 |
| GET | `/api/tickets` | 获取失败工单 |
| POST | `/api/tickets/{id}/retry` | 重试退款 |

## 测试

```bash
pytest tests/ -v
```

126 个测试，覆盖数据模型、数据库、支付网关、业务逻辑、API 路由。

## 项目结构

```
hotel_deposit_refund/
├── __init__.py
├── __main__.py          # 启动入口
├── app.py               # 应用工厂
├── database.py          # 数据库层 (SQLite)
├── models.py            # 数据模型
├── payment.py           # 支付网关 (微信/支付宝)
├── routes.py            # API 路由
├── service.py           # 业务逻辑
└── static/
    └── index.html       # Web 管理页面
tests/
├── test_app.py
├── test_database.py
├── test_models.py
├── test_payment.py
├── test_routes.py
└── test_service.py
```

## 许可证

MIT
