"""Postgres read access via psycopg3 async connection pool.

The API only READS (page_aggregates, lcp_trend, site_config). It never creates
tables or writes. The pool opens lazily and tolerates Postgres being unavailable
at startup (open(wait=False)); readiness is reported via /healthz.
"""
from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from .logging_config import get_logger

log = get_logger("api.db")


def _normalize_dsn(url: str) -> str:
    # psycopg accepts the "postgresql://" scheme; the contract uses "postgres://".
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://"):]
    return url


class Database:
    def __init__(self, dsn: str) -> None:
        self._dsn = _normalize_dsn(dsn)
        self._pool: AsyncConnectionPool | None = None

    async def start(self) -> None:
        """Create the pool without blocking on connectivity."""
        # open=False then explicit open(wait=False): the pool will connect in the
        # background and won't crash the app if Postgres isn't up yet.
        self._pool = AsyncConnectionPool(
            self._dsn,
            min_size=1,
            max_size=10,
            open=False,
            kwargs={"row_factory": dict_row},
        )
        await self._pool.open(wait=False)
        log.info("db pool created", extra={"extra": {"dsn_host": self._dsn.split("@")[-1]}})

    async def stop(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def ready(self) -> bool:
        """Quick connectivity check used by /healthz."""
        if self._pool is None:
            return False
        try:
            async with self._pool.connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute("SELECT 1")
                    await cur.fetchone()
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("db readiness check failed", extra={"extra": {"error": str(exc)}})
            return False

    async def _fetch_all(self, sql: str, params: tuple) -> list[dict[str, Any]]:
        assert self._pool is not None, "db pool not started"
        async with self._pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(sql, params)
                return await cur.fetchall()

    async def _fetch_one(self, sql: str, params: tuple) -> dict[str, Any] | None:
        assert self._pool is not None, "db pool not started"
        async with self._pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(sql, params)
                return await cur.fetchone()

    # ---- domain queries -------------------------------------------------

    async def get_site_config(self, site_id: str) -> dict[str, Any] | None:
        return await self._fetch_one(
            "SELECT sampling_rate, experiments FROM site_config WHERE site_id = %s",
            (site_id,),
        )

    async def get_top_pages(self, site_id: str, limit: int) -> list[dict[str, Any]]:
        return await self._fetch_all(
            """
            SELECT page_url, event_count, p75_lcp_ms, last_seen
            FROM page_aggregates
            WHERE site_id = %s
            ORDER BY event_count DESC
            LIMIT %s
            """,
            (site_id, limit),
        )

    async def get_trend(self, site_id: str, page_url: str) -> list[dict[str, Any]]:
        return await self._fetch_all(
            """
            SELECT bucket_ts, p75_lcp_ms, event_count
            FROM lcp_trend
            WHERE site_id = %s AND page_url = %s
            ORDER BY bucket_ts ASC
            """,
            (site_id, page_url),
        )
