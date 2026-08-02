import logging
from typing import Any

from sqlalchemy import ColumnElement, insert, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from pg.models import bothunter_leads_table

logger = logging.getLogger(__name__)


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

        try:
            async with self.async_session() as session:
                async with session.begin():
                    result = await session.execute(stmt)
                    chat_id_returning = result.scalar_one_or_none()
        except SQLAlchemyError as e:
            raise RuntimeError(f"Failed to insert bothunter lead: {e}") from e

        # `is None` rather than a falsy check: chat_id 0 is still a real insert
        if chat_id_returning is None:
            raise RuntimeError(
                "Lead probably wasn't inserted – chat_id is None after INSERT RETURNING")



    async def update_amo_lead(self, condition: ColumnElement[Any], update_values_dict: dict[str, Any]) -> Any:
        """
        Apply `update_values_dict` to every row matching `condition`.

        Returns the updated row, or None when nothing matched – callers branch
        on that to log "no lead found". Any genuine database failure is raised
        as RuntimeError, which is what every caller catches.
        """
        stmt = (
            update(bothunter_leads_table)
            .where(condition)
            .values(**update_values_dict)
            .returning(*bothunter_leads_table.c)
        )

        try:
            async with self.async_session() as session:
                async with session.begin():
                    result = await session.execute(stmt)
                    rows = result.mappings().all()
        except SQLAlchemyError as e:
            raise RuntimeError(f"Failed to update bothunter lead: {e}") from e

        if not rows:
            return None
        if len(rows) > 1:
            # chat_id is not unique in the schema, so duplicates are possible
            logger.warning(
                f"Update matched {len(rows)} bothunter_leads rows; "
                f"all were updated, returning the first."
            )

        return rows[0]
