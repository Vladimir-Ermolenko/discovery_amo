from typing import Any

from sqlalchemy import ColumnElement, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from pg.models import bothunter_leads_table


class PostgresqlManager:
    def __init__(self, db_url: str):
        engine = create_async_engine(
            db_url,
            # echo=True
            pool_pre_ping=True,  # checks if connection is alive
            pool_recycle=1800,
            pool_timeout=30
        )
        self.async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def select_amo_lead(self, *conditions: ColumnElement[Any]) -> Any:
        async with self.async_session() as session:
            async with session.begin():
                result = await session.execute(
                    select(bothunter_leads_table).where(*conditions)
                    .limit(1)
                )
                lead = result.mappings().first()

        return lead

    async def insert_amo_lead(
            self,
            chat_id: int,
            user_name: str,
            phone_number: str,
            lead_name: str,
            amo_chat_id: str,
            contact_id: int,
            user_id: int,
            amo_lead_id: int,
            source: str
    ):
        async with self.async_session() as session:
            async with session.begin():
                stmt = (
                    insert(bothunter_leads_table).values(
                        chat_id=int(chat_id),
                        user_name=user_name,
                        phone_number=phone_number,
                        lead_name=lead_name,
                        amo_chat_id=amo_chat_id,
                        contact_id=contact_id,
                        user_id=int(user_id),
                        amo_lead_id=int(amo_lead_id),
                        source=source
                    ).returning(
                        bothunter_leads_table.c.chat_id
                    )
                )

                result = await session.execute(stmt)
                telegram_chat_id_returning = result.scalar_one()
                if not telegram_chat_id_returning:
                    raise RuntimeError(
                        "Lead probably wasn't inserted – chat_id is None after INSERT RETURNING")



    async def update_amo_lead(self, condition: ColumnElement[Any], update_values_dict: dict[str, Any]) -> Any:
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
