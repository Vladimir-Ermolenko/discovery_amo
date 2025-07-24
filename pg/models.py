from sqlalchemy import Table, Column, Text, MetaData, String, BigInteger
from sqlalchemy.dialects.postgresql import TIMESTAMP, CHAR
from sqlalchemy.sql import func

# Metadata is a container for table definitions
metadata = MetaData()

messages_table = Table(
    "messages",
    metadata,
    Column("message_id", BigInteger, primary_key=True),
    Column("timestamp", TIMESTAMP(timezone=True), server_default=func.now()),
    Column("chat_id", BigInteger, nullable=True),
    Column("user_id", BigInteger, nullable=True),
    Column("chat_key", CHAR(32), nullable=True),
    Column("body", Text, nullable=True),
    schema="telegram"
)

leads_table = Table(
    "leads",
    metadata,
    Column("user_id", BigInteger, primary_key=True),
    Column("created_at", TIMESTAMP(timezone=True), server_default=func.now()),
    Column("name", String(100), nullable=True),
    Column("surname", String(100), nullable=True),
    Column("user_name", String(100), nullable=True),
    Column("phone_number", String(100), nullable=True),
    schema="telegram"
)