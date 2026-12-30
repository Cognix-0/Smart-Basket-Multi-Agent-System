from pgvector.sqlalchemy import Vector
from sqlalchemy import Column, Integer, String, Float, Boolean, ForeignKey, DateTime, Text
from sqlalchemy.orm import relationship
from datetime import datetime

from database import Base


class Shop(Base):
    __tablename__ = "shops"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    shop_type = Column(String, nullable=False)  # supermarket / local_shop
    city = Column(String, nullable=False)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)

    prices = relationship("Price", back_populates="shop")


class Product(Base):
    __tablename__ = "products"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    category = Column(String, nullable=False)
    unit = Column(String, nullable=False)  # kg / piece / packet

    prices = relationship("Price", back_populates="product")
    recipe_items = relationship("RecipeItem", back_populates="product")


class Price(Base):
    __tablename__ = "prices"

    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    shop_id = Column(Integer, ForeignKey("shops.id"), nullable=False)

    price_per_unit = Column(Float, nullable=False)
    source = Column(String, nullable=False)  # website / shop_owner / manual_demo
    available = Column(Boolean, default=True)
    updated_at = Column(DateTime, default=datetime.utcnow)

    product = relationship("Product", back_populates="prices")
    shop = relationship("Shop", back_populates="prices")


class PriceHistory(Base):
    __tablename__ = "price_history"

    id = Column(Integer, primary_key=True, index=True)
    price_id = Column(Integer, ForeignKey("prices.id"), nullable=True)
    shop_id = Column(Integer, ForeignKey("shops.id"), nullable=False)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    old_price = Column(Float, nullable=True)
    new_price = Column(Float, nullable=False)
    source = Column(String, nullable=False)
    changed_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    shop = relationship("Shop")
    product = relationship("Product")


class Recipe(Base):
    __tablename__ = "recipes"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    meal_type = Column(String, nullable=False)
    serving_count = Column(Integer, nullable=False)
    difficulty = Column(String, nullable=False)
    cooking_time_minutes = Column(Integer, nullable=False)
    description = Column(String, nullable=False)

    items = relationship("RecipeItem", back_populates="recipe")
    steps = relationship("RecipeStep", back_populates="recipe")


class RecipeVector(Base):
    """What a recipe means, as numbers. Only filled on Postgres."""
    __tablename__ = "recipe_vectors"

    recipe_id = Column(Integer, ForeignKey("recipes.id", ondelete="CASCADE"), primary_key=True)
    text = Column(String, nullable=False)
    embedding = Column(Vector(768), nullable=False)


class RecipeItem(Base):
    __tablename__ = "recipe_items"

    id = Column(Integer, primary_key=True, index=True)
    recipe_id = Column(Integer, ForeignKey("recipes.id"), nullable=False)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)

    quantity = Column(Float, nullable=False)
    unit = Column(String, nullable=False)

    recipe = relationship("Recipe", back_populates="items")
    product = relationship("Product", back_populates="recipe_items")


class RecipeStep(Base):
    __tablename__ = "recipe_steps"

    id = Column(Integer, primary_key=True, index=True)
    recipe_id = Column(Integer, ForeignKey("recipes.id"), nullable=False)

    step_number = Column(Integer, nullable=False)
    instruction = Column(String, nullable=False)

    recipe = relationship("Recipe", back_populates="steps")


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id = Column(String, primary_key=True)
    # Opaque per-browser token. Scopes a chat to its creator so one visitor
    # cannot list, read or delete another visitor's conversations.
    owner_token = Column(String, nullable=True, index=True)
    title = Column(String, nullable=False, default="New grocery plan")
    city = Column(String, nullable=False, default="Galle")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    messages = relationship(
        "ChatMessage",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="ChatMessage.created_at",
    )
    # Without these, deleting a chat left the remembered name/occupation and the
    # agent trace behind as orphan rows.
    memory = relationship(
        "ConversationMemory",
        back_populates="session",
        cascade="all, delete-orphan",
    )
    agent_runs = relationship(
        "AgentRun",
        back_populates="session",
        cascade="all, delete-orphan",
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("chat_sessions.id"), nullable=False, index=True)
    role = Column(String, nullable=False)
    content = Column(Text, nullable=False)
    payload_json = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    session = relationship("ChatSession", back_populates="messages")


class ConversationMemory(Base):
    __tablename__ = "conversation_memory"

    session_id = Column(String, ForeignKey("chat_sessions.id"), primary_key=True)
    facts_json = Column(Text, nullable=False, default="{}")
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    session = relationship("ChatSession", back_populates="memory")


class UserMemory(Base):
    """Facts remembered across sessions for one browser/owner token.

    ConversationMemory is scoped to a single chat. This table lets the agent
    recall a returning visitor's name and preferences on a brand new chat.
    """

    __tablename__ = "user_memory"

    owner_token = Column(String, primary_key=True)
    facts_json = Column(Text, nullable=False, default="{}")
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("chat_sessions.id"), nullable=True, index=True)
    agent_name = Column(String, nullable=False)
    status = Column(String, nullable=False, default="completed")
    summary = Column(Text, nullable=False)
    duration_ms = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    session = relationship("ChatSession", back_populates="agent_runs")


class ImportRun(Base):
    __tablename__ = "import_runs"

    id = Column(Integer, primary_key=True, index=True)
    filename = Column(String, nullable=False)
    source_name = Column(String, nullable=False)
    status = Column(String, nullable=False)
    rows_seen = Column(Integer, nullable=False, default=0)
    prices_created = Column(Integer, nullable=False, default=0)
    prices_updated = Column(Integer, nullable=False, default=0)
    errors = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
