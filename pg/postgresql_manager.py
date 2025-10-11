from sqlalchemy import select, insert
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker

class PostgresqlManager:
    def __init__(self):
        pass