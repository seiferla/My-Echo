"""The shutdown cleanup of the app lifespan must run even when the app stops with an error."""
import asyncio
import unittest
from unittest.mock import AsyncMock, patch

import main


class TestLifespanCleanup(unittest.IsolatedAsyncioTestCase):
    async def _run_and_fail(self):
        async with main.lifespan(main.app):
            raise RuntimeError("stopped")

    async def test_opens_and_closes_the_database(self):
        with patch.object(main, "init_db", AsyncMock()) as init, patch.object(main, "close_db", AsyncMock()) as close:
            async with main.lifespan(main.app):
                init.assert_awaited_once()
                close.assert_not_awaited()
            close.assert_awaited_once()

    async def test_closes_the_database_when_the_app_stops_with_an_error(self):
        with patch.object(main, "init_db", AsyncMock()), patch.object(main, "close_db", AsyncMock()) as close:
            with self.assertRaises(RuntimeError):
                await self._run_and_fail()
            close.assert_awaited_once()

    async def test_finishes_pending_usage_rows_before_the_pool_closes(self):
        stored = []

        async def store_row():
            await asyncio.sleep(0.01)
            stored.append("row")

        async def close():
            # The usage row must already be written when the pool closes.
            self.assertEqual(stored, ["row"])

        task = asyncio.create_task(store_row())
        main._usage_tasks.add(task)
        task.add_done_callback(main._usage_tasks.discard)
        close_mock = AsyncMock(side_effect=close)
        with patch.object(main, "init_db", AsyncMock()), patch.object(main, "close_db", close_mock):
            with self.assertRaises(RuntimeError):
                await self._run_and_fail()
        close_mock.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
