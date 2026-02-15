"""酒店押金退款模块 - 数据库访问层"""

import aiosqlite

from .models import DepositRecord, RefundOrder, Ticket


class Database:
    """SQLite 数据访问层，提供 deposit/refund/ticket 的 CRUD 操作"""

    def __init__(self, db_path: str = "deposit_refund.db"):
        self._db_path = db_path
        self._conn: aiosqlite.Connection | None = None

    async def init(self):
        """初始化数据库连接并创建表结构"""
        self._conn = await aiosqlite.connect(self._db_path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS deposit_records (
                deposit_id TEXT PRIMARY KEY,
                room_number TEXT NOT NULL,
                card_id TEXT NOT NULL,
                guest_name TEXT NOT NULL,
                deposit_amount INTEGER NOT NULL,
                payment_channel TEXT NOT NULL,
                original_trade_no TEXT NOT NULL,
                check_in_time TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active'
            );

            CREATE TABLE IF NOT EXISTS refund_orders (
                refund_id TEXT PRIMARY KEY,
                deposit_id TEXT NOT NULL,
                refund_amount INTEGER NOT NULL,
                payment_channel TEXT NOT NULL,
                original_trade_no TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                channel_refund_id TEXT NOT NULL DEFAULT '',
                completed_at TEXT NOT NULL DEFAULT '',
                error_msg TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (deposit_id) REFERENCES deposit_records(deposit_id)
            );

            CREATE TABLE IF NOT EXISTS tickets (
                ticket_id TEXT PRIMARY KEY,
                refund_id TEXT NOT NULL,
                deposit_id TEXT NOT NULL,
                room_number TEXT NOT NULL,
                guest_name TEXT NOT NULL,
                refund_amount INTEGER NOT NULL,
                payment_channel TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                error_msg TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (refund_id) REFERENCES refund_orders(refund_id),
                FOREIGN KEY (deposit_id) REFERENCES deposit_records(deposit_id)
            );
        """)
        await self._conn.commit()

    async def close(self):
        """关闭数据库连接"""
        if self._conn:
            await self._conn.close()
            self._conn = None

    # ---- Deposit CRUD ----

    async def create_deposit(self, deposit: DepositRecord) -> None:
        """插入押金记录"""
        d = deposit.to_dict()
        await self._conn.execute(
            """INSERT INTO deposit_records
               (deposit_id, room_number, card_id, guest_name, deposit_amount,
                payment_channel, original_trade_no, check_in_time, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (d["deposit_id"], d["room_number"], d["card_id"], d["guest_name"],
             d["deposit_amount"], d["payment_channel"], d["original_trade_no"],
             d["check_in_time"], d["status"]),
        )
        await self._conn.commit()

    async def get_deposit_by_id(self, deposit_id: str) -> DepositRecord | None:
        async with self._conn.execute(
            "SELECT * FROM deposit_records WHERE deposit_id = ?", (deposit_id,)
        ) as cur:
            row = await cur.fetchone()
            return DepositRecord.from_dict(dict(row)) if row else None

    async def get_deposit_by_room(self, room_number: str) -> DepositRecord | None:
        """按房间号查找状态为 active 的押金记录"""
        async with self._conn.execute(
            "SELECT * FROM deposit_records WHERE room_number = ? AND status = 'active' ORDER BY check_in_time DESC LIMIT 1",
            (room_number,),
        ) as cur:
            row = await cur.fetchone()
            return DepositRecord.from_dict(dict(row)) if row else None

    async def get_deposit_by_card(self, card_id: str) -> DepositRecord | None:
        """按房卡号查找状态为 active 的押金记录"""
        async with self._conn.execute(
            "SELECT * FROM deposit_records WHERE card_id = ? AND status = 'active' ORDER BY check_in_time DESC LIMIT 1",
            (card_id,),
        ) as cur:
            row = await cur.fetchone()
            return DepositRecord.from_dict(dict(row)) if row else None

    async def update_deposit_status(self, deposit_id: str, status: str) -> None:
        await self._conn.execute(
            "UPDATE deposit_records SET status = ? WHERE deposit_id = ?",
            (status, deposit_id),
        )
        await self._conn.commit()

    # ---- RefundOrder CRUD ----

    async def create_refund_order(self, order: RefundOrder) -> None:
        d = order.to_dict()
        await self._conn.execute(
            """INSERT INTO refund_orders
               (refund_id, deposit_id, refund_amount, payment_channel,
                original_trade_no, status, created_at, channel_refund_id,
                completed_at, error_msg)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (d["refund_id"], d["deposit_id"], d["refund_amount"],
             d["payment_channel"], d["original_trade_no"], d["status"],
             d["created_at"], d["channel_refund_id"], d["completed_at"],
             d["error_msg"]),
        )
        await self._conn.commit()

    async def get_refund_by_id(self, refund_id: str) -> RefundOrder | None:
        async with self._conn.execute(
            "SELECT * FROM refund_orders WHERE refund_id = ?", (refund_id,)
        ) as cur:
            row = await cur.fetchone()
            return RefundOrder.from_dict(dict(row)) if row else None

    async def get_refunds_by_deposit_id(self, deposit_id: str) -> list[RefundOrder]:
        """按押金记录 ID 查找关联的退款单"""
        async with self._conn.execute(
            "SELECT * FROM refund_orders WHERE deposit_id = ? ORDER BY created_at DESC",
            (deposit_id,),
        ) as cur:
            rows = await cur.fetchall()
            return [RefundOrder.from_dict(dict(r)) for r in rows]


    async def update_refund_status(
        self,
        refund_id: str,
        status: str,
        channel_refund_id: str | None = None,
        error_msg: str | None = None,
    ) -> None:
        """事务方式更新退款状态（需求 7.2）"""
        fields = ["status = ?"]
        params: list = [status]

        if channel_refund_id is not None:
            fields.append("channel_refund_id = ?")
            params.append(channel_refund_id)

        if error_msg is not None:
            fields.append("error_msg = ?")
            params.append(error_msg)

        if status == "refunded":
            from datetime import datetime, timezone
            fields.append("completed_at = ?")
            params.append(datetime.now(timezone.utc).isoformat())

        params.append(refund_id)
        sql = f"UPDATE refund_orders SET {', '.join(fields)} WHERE refund_id = ?"
        await self._conn.execute(sql, params)
        await self._conn.commit()

    async def query_refunds(
        self,
        room_number: str | None = None,
        refund_id: str | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
    ) -> list[RefundOrder]:
        """查询退款记录，支持多种过滤条件"""
        if refund_id:
            order = await self.get_refund_by_id(refund_id)
            return [order] if order else []

        if room_number:
            # room_number 在 deposit_records 表，需要 JOIN
            sql = """SELECT r.* FROM refund_orders r
                     JOIN deposit_records d ON r.deposit_id = d.deposit_id
                     WHERE d.room_number = ?"""
            params: list = [room_number]
            if start_time:
                sql += " AND r.created_at >= ?"
                params.append(start_time)
            if end_time:
                sql += " AND r.created_at <= ?"
                params.append(end_time)
            sql += " ORDER BY r.created_at DESC"
            async with self._conn.execute(sql, params) as cur:
                rows = await cur.fetchall()
                return [RefundOrder.from_dict(dict(r)) for r in rows]

        # 仅按时间范围
        sql = "SELECT * FROM refund_orders WHERE 1=1"
        params = []
        if start_time:
            sql += " AND created_at >= ?"
            params.append(start_time)
        if end_time:
            sql += " AND created_at <= ?"
            params.append(end_time)
        sql += " ORDER BY created_at DESC"
        async with self._conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
            return [RefundOrder.from_dict(dict(r)) for r in rows]

    # ---- Ticket CRUD ----

    async def create_ticket(self, ticket: Ticket) -> None:
        d = ticket.to_dict()
        await self._conn.execute(
            """INSERT INTO tickets
               (ticket_id, refund_id, deposit_id, room_number, guest_name,
                refund_amount, payment_channel, status, created_at, error_msg)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (d["ticket_id"], d["refund_id"], d["deposit_id"], d["room_number"],
             d["guest_name"], d["refund_amount"], d["payment_channel"],
             d["status"], d["created_at"], d["error_msg"]),
        )
        await self._conn.commit()

    async def get_tickets(self, status: str = "pending") -> list[Ticket]:
        async with self._conn.execute(
            "SELECT * FROM tickets WHERE status = ? ORDER BY created_at DESC",
            (status,),
        ) as cur:
            rows = await cur.fetchall()
            return [Ticket.from_dict(dict(r)) for r in rows]

    async def get_ticket_by_id(self, ticket_id: str) -> Ticket | None:
        async with self._conn.execute(
            "SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)
        ) as cur:
            row = await cur.fetchone()
            return Ticket.from_dict(dict(row)) if row else None

    async def update_ticket_status(self, ticket_id: str, status: str) -> None:
        await self._conn.execute(
            "UPDATE tickets SET status = ? WHERE ticket_id = ?",
            (status, ticket_id),
        )
        await self._conn.commit()
