from sqlalchemy import (
  Column, Integer, String, Text, DateTime, func, UniqueConstraint, ForeignKey, Index
)
from .connection import Base
class AccountCategory(Base):
  __tablename__ = "account_categories"
  id = Column(Integer, primary_key=True, autoincrement=True)
  user_id = Column(String(100), nullable=True, index=True)
  name = Column(String(100), nullable=False)
  color = Column(String(7), nullable=True)
  created_at = Column(DateTime, server_default=func.now(), nullable=False)
  updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)
Index("uq_account_categories_owner_name", AccountCategory.user_id, func.lower(AccountCategory.name), unique=True,
  sqlite_where=AccountCategory.user_id.isnot(None), postgresql_where=AccountCategory.user_id.isnot(None))
Index("uq_account_categories_local_name", func.lower(AccountCategory.name), unique=True,
  sqlite_where=AccountCategory.user_id.is_(None), postgresql_where=AccountCategory.user_id.is_(None))
class Account(Base):
  __tablename__ = "accounts"
  __table_args__ = (
    UniqueConstraint("user_id", "uid", name="uq_accounts_user_id_uid"),
    Index("ix_accounts_user_category", "user_id", "category_id"),
  )
  id = Column(Integer, primary_key=True, autoincrement=True)
  category_id = Column(Integer, ForeignKey("account_categories.id", ondelete="SET NULL"), nullable=True)
  user_id = Column(String(100), nullable=True, index=True)
  uid = Column(String(50), nullable=False, index=True)
  credential_encryption_version = Column(Integer, nullable=False, default=2, server_default="2")
  password = Column(Text, nullable=True)
  two_fa = Column(Text, nullable=True)
  cookie = Column(Text, nullable=True)
  token = Column(Text, nullable=True)
  email = Column(String(150), nullable=True)
  pass_mail = Column(Text, nullable=True)
  mail_recovery = Column(String(150), nullable=True)
  token_hotmail = Column(Text, nullable=True)
  client_id = Column(String(100), nullable=True)
  proxy = Column(String(255), nullable=True)
  profile_name = Column(String(150), nullable=True)
  avatar_url = Column(Text, nullable=True)
  profile_path = Column(String(255), nullable=True)
  status = Column(String(20), default="NEW", nullable=False)
  login_status = Column(String(30), default="NOT_LOGGED", nullable=False)
  status_checked_at = Column(DateTime, nullable=True)
  last_login_at = Column(DateTime, nullable=True)
  first_login_at = Column(DateTime, nullable=True)
  created_at = Column(DateTime, server_default=func.now(), nullable=False)