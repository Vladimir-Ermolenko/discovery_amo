from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Integer,
    MetaData,
    String,
    Table,
    Text,
)
from sqlalchemy.dialects.postgresql import CHAR, TIMESTAMP, UUID
from sqlalchemy.sql import func

# Metadata is a container for table definitions
metadata = MetaData()

telegram_messages_table = Table(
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

telegram_leads_table = Table(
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

whatsapp_messages_table = Table(
    "messages",
    metadata,
    Column("message_id", String(100), primary_key=True),
    Column("timestamp", TIMESTAMP(timezone=True), server_default=func.now()),
    Column("chat_id", String(50), nullable=True),
    Column("user_id", String(50), nullable=True),
    Column("chat_key", CHAR(32), nullable=True),
    Column("body", Text, nullable=True),
    schema="whatsapp"
)

whatsapp_leads_table = Table(
    "leads",
    metadata,
    Column("user_id", String(50), primary_key=True),
    Column("created_at", TIMESTAMP(timezone=True), server_default=func.now()),
    Column("name", String(100), nullable=True),
    Column("surname", String(100), nullable=True),
    Column("phone_number", String(100), nullable=True),
    schema="whatsapp"
)

countries_table = Table(
    "countries",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("month", Text, nullable=True),
    Column("country", Text, nullable=True),
    schema="public"
)

bothunter_leads_table = Table(
    "bothunter_leads",
    metadata,
    Column("chat_id", BigInteger),
    Column("user_name", Text),
    Column("phone_number", Text),
    Column("lead_name", Text),
    Column("amo_chat_id", UUID),
    Column("contact_id", BigInteger),
    Column("user_id", BigInteger),
    Column("selections_num", Integer, server_default="0"),
    Column("selection_last_timestamp", TIMESTAMP(timezone=True), nullable=True),
    Column("id", BigInteger, primary_key=True),
    Column("price_followup_sent", Boolean, nullable=False),
    Column("amo_lead_id", BigInteger),
    Column("blocked", Boolean, nullable=False),
    Column("source", Text, nullable=False),
    Column("ping_1_sent", Boolean, nullable=False),
    # A selection that has been built but not yet sent, because we are waiting
    # for the lead to give us a phone number. Non-null means "awaiting a phone" —
    # there is no separate flag to drift out of sync with it. The timestamp is
    # its own, not selection_last_timestamp, which counts delivered selections.
    Column("pending_selection", Text, nullable=True),
    Column("pending_selection_at", TIMESTAMP(timezone=True), nullable=True),
    # one-shot, like price_followup_sent and ping_1_sent: the sweep runs every
    # 10 minutes and would otherwise resend on every tick past the threshold
    Column("not_responding_message_sent", Boolean, nullable=False),
    schema="amo"
)