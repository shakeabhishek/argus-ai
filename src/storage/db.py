import os
from sqlalchemy import create_engine, Column, String, Float, Text, JSON
from sqlalchemy.orm import declarative_base, sessionmaker
from config import config

DATABASE_URL = os.getenv("DATABASE_URL")
# SQLAlchemy 2.1 maps a bare postgresql:// URL to psycopg 3; the image ships psycopg2.
if DATABASE_URL and DATABASE_URL.startswith(("postgresql://", "postgres://")):
    DATABASE_URL = "postgresql+psycopg2://" + DATABASE_URL.split("://", 1)[1]

Base = declarative_base()

class TaskRecord(Base):
    __tablename__ = 'tasks'
    
    id = Column(String, primary_key=True)
    title = Column(String, nullable=False)
    status = Column(String, nullable=False)
    priority = Column(String, nullable=False)
    source = Column(String, nullable=False)
    context = Column(String)
    due_at = Column(String)
    due_human = Column(String)
    hours_remaining = Column(Float)
    notes = Column(Text)
    url = Column(String)
    category = Column(String)
    points_possible = Column(Float)
    created_at = Column(String)
    updated_at = Column(String)
    metadata_json = Column(JSON, default={})

engine = None
SessionLocal = None

if DATABASE_URL:
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
