from __future__ import annotations
from sqlalchemy import Column, Integer, String, Text, ForeignKey, Table, create_engine, DateTime, Date
from sqlalchemy.orm import declarative_base, relationship, sessionmaker
from datetime import datetime
import os

DB_PATH = os.environ.get("TEAM_PORTAL_DB", "team_portal.db")
engine = create_engine(f"sqlite:///{DB_PATH}", connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
Base = declarative_base()

task_assignees = Table(
    "task_assignees",
    Base.metadata,
    Column("task_id", ForeignKey("tasks.id"), primary_key=True),
    Column("member_id", ForeignKey("team_members.id"), primary_key=True),
)

task_teams = Table(
    "task_teams",
    Base.metadata,
    Column("task_id", ForeignKey("tasks.id"), primary_key=True),
    Column("team_id", ForeignKey("teams.id"), primary_key=True),
)

class Team(Base):
    __tablename__ = "teams"
    id = Column(Integer, primary_key=True)
    name = Column(String, unique=True, nullable=False)
    lead_name = Column(String, nullable=True)
    lead_email = Column(String, nullable=True)
    members = relationship("TeamMember", back_populates="team")

class TeamMember(Base):
    __tablename__ = "team_members"
    id = Column(Integer, primary_key=True)
    full_name = Column(String, nullable=False)
    email = Column(String, nullable=False)
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=False)
    team = relationship("Team", back_populates="members")
    tasks = relationship("Task", secondary=task_assignees, back_populates="assignees")

class Management(Base):
    __tablename__ = "management"
    id = Column(Integer, primary_key=True)
    full_name = Column(String, nullable=False)
    role = Column(String, nullable=False)
    email = Column(String, nullable=False)

class Task(Base):
    __tablename__ = "tasks"
    id = Column(Integer, primary_key=True)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    start_date = Column(Date, nullable=True)
    end_date = Column(Date, nullable=True)
    created_by_name = Column(String, nullable=True)
    created_by_email = Column(String, nullable=True)
    status = Column(String, nullable=False, default="Open")
    assignees = relationship("TeamMember", secondary=task_assignees, back_populates="tasks")
    teams = relationship("Team", secondary=task_teams, backref="tasks")
    updates = relationship("Update", back_populates="task", cascade="all, delete-orphan")

class Update(Base):
    __tablename__ = "updates"
    id = Column(Integer, primary_key=True)
    task_id = Column(Integer, ForeignKey("tasks.id"), nullable=False)
    author_id = Column(Integer, ForeignKey("team_members.id"), nullable=False)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    author = relationship("TeamMember")
    task = relationship("Task", back_populates="updates")
