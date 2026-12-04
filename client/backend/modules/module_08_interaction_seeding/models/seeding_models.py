from datetime import datetime, timedelta, timezone
from sqlalchemy import (
  Boolean, Column, Date, Integer, String, Text, DateTime, ForeignKey, Index, UniqueConstraint, text
)
from sqlalchemy.orm import relationship
from modules.module_02_account_manager.database.connection import Base
VN_TZ = timezone(timedelta(hours=7))
def vn_now() -> datetime:
  return datetime.now(VN_TZ).replace(tzinfo=None)
class SeedingTarget(Base):
  __tablename__ = "seeding_targets"
  id = Column(Integer, primary_key=True, autoincrement=True)
  target_type = Column(String(20), nullable=False)
  fb_id = Column(String(100), nullable=False)
  url = Column(Text, nullable=False)
  display_name = Column(String(255), nullable=True)
  created_by = Column(Integer, nullable=True)
  created_at = Column(DateTime, default=vn_now)
  updated_at = Column(DateTime, default=vn_now, onupdate=vn_now)
  campaign_targets = relationship("SeedingCampaignTarget", back_populates="target", cascade="all, delete-orphan")
  tasks = relationship("SeedingTask", back_populates="target", cascade="all, delete-orphan")
class SeedingCampaign(Base):
  __tablename__ = "seeding_campaigns"
  id = Column(Integer, primary_key=True, autoincrement=True)
  campaign_type = Column(String(20), nullable=False)
  actions = Column(String(100), nullable=False)
  reactions = Column(String(100), nullable=True)
  account_count = Column(Integer, nullable=False)
  delay_seconds_min = Column(Integer, default=30)
  delay_seconds_max = Column(Integer, default=60)
  status = Column(String(20), default="PENDING")
  total_planned = Column(Integer, default=0)
  total_success = Column(Integer, default=0)
  total_failed = Column(Integer, default=0)
  created_by = Column(Integer, nullable=True)
  started_at = Column(DateTime, nullable=True)
  finished_at = Column(DateTime, nullable=True)
  created_at = Column(DateTime, default=vn_now)
  updated_at = Column(DateTime, default=vn_now, onupdate=vn_now)
  campaign_targets = relationship("SeedingCampaignTarget", back_populates="campaign", cascade="all, delete-orphan")
  comments = relationship("SeedingComment", back_populates="campaign", cascade="all, delete-orphan")
  tasks = relationship("SeedingTask", back_populates="campaign", cascade="all, delete-orphan")
  __table_args__ = (
    Index("idx_seeding_campaigns_history", "campaign_type", "created_at"),
  )
  @property
  def target_summary(self) -> str:
    if self.campaign_targets and len(self.campaign_targets) > 0:
      ct = self.campaign_targets[0]
      if ct.display_name:
        return ct.display_name
      if ct.target and ct.target.display_name:
        return ct.target.display_name
      if ct.target_url:
        return ct.target_url
      if ct.target and ct.target.url:
        return ct.target.url
    if self.tasks and len(self.tasks) > 0:
      tk = self.tasks[0]
      if tk.display_name:
        return tk.display_name
      if tk.target_url:
        return tk.target_url
    return ""
class SeedingCampaignTarget(Base):
  __tablename__ = "seeding_campaign_targets"
  id = Column(Integer, primary_key=True, autoincrement=True)
  campaign_id = Column(Integer, ForeignKey("seeding_campaigns.id", ondelete="CASCADE"), nullable=False)
  target_id = Column(Integer, ForeignKey("seeding_targets.id", ondelete="SET NULL"), nullable=True)
  display_name = Column(String(255), nullable=True)
  target_url = Column(Text, nullable=True)
  note = Column(Text, nullable=True)
  source = Column(String(10), default="MANUAL")
  planned_count = Column(Integer, default=0)
  success_count = Column(Integer, default=0)
  failed_count = Column(Integer, default=0)
  campaign = relationship("SeedingCampaign", back_populates="campaign_targets")
  target = relationship("SeedingTarget", back_populates="campaign_targets")
  tasks = relationship("SeedingTask", back_populates="campaign_target", cascade="all, delete-orphan")
  __table_args__ = (
    UniqueConstraint("campaign_id", "target_id", name="unique_campaign_target"),
    Index("idx_seeding_campaign_targets_target", "target_id"),
  )
class SeedingComment(Base):
  __tablename__ = "seeding_comments"
  id = Column(Integer, primary_key=True, autoincrement=True)
  campaign_id = Column(Integer, ForeignKey("seeding_campaigns.id", ondelete="CASCADE"), nullable=True)
  created_by = Column(Integer, nullable=True)
  content = Column(Text, nullable=False)
  created_at = Column(DateTime, default=vn_now)
  campaign = relationship("SeedingCampaign", back_populates="comments")
  __table_args__ = (
    Index("idx_seeding_comments_user", "created_by", "campaign_id"),
  )
class SeedingTask(Base):
  __tablename__ = "seeding_tasks"
  id = Column(Integer, primary_key=True, autoincrement=True)
  campaign_id = Column(Integer, ForeignKey("seeding_campaigns.id", ondelete="CASCADE"), nullable=False)
  campaign_target_id = Column(Integer, ForeignKey("seeding_campaign_targets.id", ondelete="CASCADE"), nullable=False)
  target_id = Column(Integer, ForeignKey("seeding_targets.id", ondelete="SET NULL"), nullable=True)
  display_name = Column(String(255), nullable=True)
  target_url = Column(Text, nullable=True)
  account_uid = Column(String(100), nullable=False)
  action = Column(String(20), nullable=False)
  reaction = Column(String(10), nullable=True)
  comment_id = Column(Integer, ForeignKey("seeding_comments.id", ondelete="SET NULL"), nullable=True)
  status = Column(String(20), default="PENDING")
  error_message = Column(Text, nullable=True)
  scheduled_at = Column(DateTime, default=vn_now)
  started_at = Column(DateTime, nullable=True)
  finished_at = Column(DateTime, nullable=True)
  created_at = Column(DateTime, default=vn_now)
  campaign = relationship("SeedingCampaign", back_populates="tasks")
  campaign_target = relationship("SeedingCampaignTarget", back_populates="tasks")
  target = relationship("SeedingTarget", back_populates="tasks")
  comment = relationship("SeedingComment")
  __table_args__ = (
    Index("idx_seeding_tasks_queue", "status", "scheduled_at"),
    Index("idx_seeding_tasks_campaign", "campaign_id", "status"),
    Index("idx_seeding_tasks_account", "account_uid", "finished_at"),
    Index(
      "uq_seeding_tasks_once",
      "account_uid", "target_id", "action",
      unique=True,
      sqlite_where=text("status IN ('PENDING', 'RUNNING', 'SUCCESS')"),
      postgresql_where=text("status IN ('PENDING', 'RUNNING', 'SUCCESS')")
    ),
  )
class SeedingPostFetchJob(Base):
  __tablename__ = "seeding_post_fetch_jobs"
  id = Column(Integer, primary_key=True, autoincrement=True)
  created_by = Column(Integer, nullable=True)
  source_url = Column(Text, nullable=False)
  source_key = Column(String(255), nullable=False)
  source_name = Column(String(255), nullable=True)
  account_uid = Column(String(50), nullable=False)
  status = Column(String(20), nullable=False, default="RUNNING")
  stop_reason = Column(String(30), nullable=True)
  found_count = Column(Integer, nullable=False, default=0)
  new_count = Column(Integer, nullable=False, default=0)
  error_message = Column(Text, nullable=True)
  started_at = Column(DateTime, default=vn_now)
  finished_at = Column(DateTime, nullable=True)
  heartbeat_at = Column(DateTime, nullable=True)
  __table_args__ = (
    Index("idx_seeding_post_fetch_jobs_owner", "created_by", "id"),
  )
class SeedingFetchedPost(Base):
  __tablename__ = "seeding_fetched_posts"
  id = Column(Integer, primary_key=True, autoincrement=True)
  created_by = Column(Integer, nullable=True)
  source_key = Column(String(255), nullable=False)
  post_key = Column(String(255), nullable=False)
  post_url = Column(Text, nullable=False)
  target_url = Column(Text, nullable=False)
  target_fb_id = Column(String(100), nullable=False)
  content = Column(Text, nullable=True)
  post_type = Column(String(20), nullable=True)
  published_at = Column(Date, nullable=True)
  published_text = Column(Text, nullable=True)
  reaction_count = Column(Integer, nullable=False, default=0)
  comment_count = Column(Integer, nullable=False, default=0)
  share_count = Column(Integer, nullable=False, default=0)
  is_pinned = Column(Boolean, nullable=False, default=False)
  first_job_id = Column(Integer, nullable=True)
  last_job_id = Column(Integer, nullable=True)
  created_at = Column(DateTime, default=vn_now)
  updated_at = Column(DateTime, default=vn_now, onupdate=vn_now)
  __table_args__ = (
    Index("uq_seeding_fetched_posts_key", "created_by", "source_key", "post_key", unique=True),
    Index("idx_seeding_fetched_posts_list", "created_by", "source_key", "id"),
  )
class SeedingTemplate(Base):
  __tablename__ = "seeding_templates"
  id = Column(Integer, primary_key=True, autoincrement=True)
  created_by = Column(Integer, nullable=True)
  campaign_type = Column(String(20), nullable=False, default="POST")
  name = Column(String(120), nullable=False)
  config = Column(Text, nullable=False)
  created_at = Column(DateTime, default=vn_now)
  updated_at = Column(DateTime, default=vn_now, onupdate=vn_now)
  __table_args__ = (
    Index("uq_seeding_templates_name", "created_by", "campaign_type", "name", unique=True),
  )