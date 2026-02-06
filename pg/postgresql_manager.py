from typing import Any
from sqlalchemy import select, insert, update, ColumnElement
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker

from pg.models import bothunter_leads_table


class PostgresqlManager:
    def __init__(self, db_url, ):
        engine = create_async_engine(
            db_url,
            # echo=True
            pool_pre_ping=True,  # checks if connection is alive
            pool_recycle=1800,
            pool_timeout=30
        )
        self.async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def select_amo_lead(self, *conditions: ColumnElement,):
        async with self.async_session() as session:
            async with session.begin():
                result = await session.execute(
                    select(bothunter_leads_table.c).where(*conditions)
                    .limit(1)
                )
                lead = result.mappings().first()

        return lead

    async def insert_amo_lead(
            self,
            telegram_chat_id: int,
            telegram_user_name: str,
            phone_number: str,
            lead_name: str,
            chat_id: str,
            contact_id: int,
            telegram_user_id: int,
            amo_lead_id: int
    ):
        async with self.async_session() as session:
            async with session.begin():
                stmt = (
                    insert(bothunter_leads_table).values(
                        telegram_chat_id=int(telegram_chat_id),
                        telegram_user_name=telegram_user_name,
                        phone_number=phone_number,
                        lead_name=lead_name,
                        chat_id=chat_id,
                        contact_id=contact_id,
                        telegram_user_id=int(telegram_user_id),
                        amo_lead_id=int(amo_lead_id)
                    ).returning(
                        bothunter_leads_table.c.telegram_chat_id
                    )
                )

                result = await session.execute(stmt)
                telegram_chat_id_returning = result.scalar_one()
                if not telegram_chat_id_returning:
                    raise RuntimeError(
                        "Lead probably wasn't inserted – telegram_chat_id is None after INSERT RETURNING")



    async def update_amo_lead(self, condition: ColumnElement, update_values_dict: dict[str, Any]):
        async with self.async_session() as session:
            async with session.begin():
                stmt = (
                    update(bothunter_leads_table)
                    .where(condition)
                    .values(**update_values_dict)
                    .returning(*bothunter_leads_table.c)
                )

                result = await session.execute(stmt)
                row = result.mappings().one()
                if not row:
                    raise RuntimeError(
                        "Update probably wasn't handled as we got empty row as return")

                return row
