"""python -m hotel_deposit_refund 入口"""

import os

from aiohttp import web

from .app import create_app

if __name__ == "__main__":
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8080"))
    web.run_app(create_app(), host=host, port=port)
