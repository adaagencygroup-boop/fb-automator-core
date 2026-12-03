"""PostgreSQL-only persistence for Module 7 campaigns and runtime logs."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import threading
import uuid
from typing import Any


logger = logging.getLogger(__name__)


class CloudHistoryStore:
    """Write campaign metadata, run summaries and task outcomes to PostgreSQL."""

    def __init__(self) -> None:
        self._runs: dict[str, dict[str, Any]] = {}
        self._cloud_ready: set[str] = set()
        self._lock = threading.RLock()

    @staticmethod
    def _db():
        from core.database.connection import db

        return db

    def initialize_run(
        self,
        *,
        run_id: str,
        requested_campaign_id: str | None,
        owner: str | None,
        campaign_name: str,
        description: str | None,
        action_type: str,
        config: dict[str, Any],
    ) -> tuple[str, int]:
        owner_key = owner or ""
        campaign_id = str(requested_campaign_id or "").strip() or str(uuid.uuid4())
        run_number = 1
        config_json = json.dumps(config, ensure_ascii=False, default=str)
        cloud_ready = False

        try:
            with self._db().session() as cursor:
                cursor.execute(
                    "SELECT owner_key FROM group_spam_campaigns WHERE campaign_id = %s FOR UPDATE",
                    (campaign_id,),
                )
                existing = cursor.fetchone()
                if existing and str(existing["owner_key"] or "") != owner_key:
                    campaign_id = str(uuid.uuid4())

                cursor.execute(
                    """
                    INSERT INTO group_spam_campaigns
                        (campaign_id, owner_key, name, description, action_type, status)
                    VALUES (%s, %s, %s, %s, %s, 'QUEUED')
                    ON CONFLICT (campaign_id) DO UPDATE SET
                        name = EXCLUDED.name,
                        description = EXCLUDED.description,
                        action_type = EXCLUDED.action_type,
                        status = EXCLUDED.status,
                        updated_at = now()
                    WHERE group_spam_campaigns.owner_key = EXCLUDED.owner_key
                    """,
                    (campaign_id, owner_key, campaign_name, description, action_type),
                )
                cursor.execute(
                    "SELECT COALESCE(MAX(run_number), 0) + 1 AS next_number "
                    "FROM group_spam_runs WHERE campaign_id = %s",
                    (campaign_id,),
                )
                row = cursor.fetchone()
                run_number = int(row["next_number"] if row else 1)
                cursor.execute(
                    """
                    INSERT INTO group_spam_runs
                        (run_id, campaign_id, run_number, owner_key, campaign_name,
                         action_type, config_json, status, total_planned,
                         total_success, total_failed, total_skipped, synced_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, 'FAILED',
                            0, 0, 0, 0, now())
                    """,
                    (
                        run_id, campaign_id, run_number, owner_key, campaign_name,
                        action_type, config_json,
                    ),
                )
            cloud_ready = True
        except Exception:
            logger.warning("Cannot initialize Module 7 campaign in PostgreSQL", exc_info=True)

        metadata = {
            "run_id": run_id,
            "campaign_id": campaign_id,
            "run_number": run_number,
            "owner_key": owner_key,
            "campaign_name": campaign_name,
            "description": description,
            "action_type": action_type,
            "config_json": config_json,
            "status": "QUEUED",
            "total_planned": 0,
            "total_success": 0,
            "total_failed": 0,
            "total_skipped": 0,
            "started_at": None,
            "finished_at": None,
        }
        with self._lock:
            self._runs[run_id] = metadata
            if cloud_ready:
                self._cloud_ready.add(run_id)
        return campaign_id, run_number

    def _upsert_cloud_campaign(self, metadata: dict[str, Any]) -> bool:
        try:
            row = self._db().fetch_one(
                """
                INSERT INTO group_spam_campaigns
                    (campaign_id, owner_key, name, description, action_type, status)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (campaign_id) DO UPDATE SET
                    name = EXCLUDED.name,
                    description = EXCLUDED.description,
                    action_type = EXCLUDED.action_type,
                    status = EXCLUDED.status,
                    updated_at = now()
                WHERE group_spam_campaigns.owner_key = EXCLUDED.owner_key
                RETURNING campaign_id
                """,
                (
                    metadata["campaign_id"], metadata["owner_key"],
                    metadata["campaign_name"], metadata.get("description"),
                    metadata["action_type"], self._campaign_status(metadata.get("status")),
                ),
            )
            return bool(row)
        except Exception:
            logger.warning("Cannot write Module 7 campaign metadata to PostgreSQL", exc_info=True)
            return False

    def _upsert_cloud_run(self, metadata: dict[str, Any]) -> bool:
        try:
            self._db().execute(
                """
                INSERT INTO group_spam_runs
                    (run_id, campaign_id, run_number, owner_key, campaign_name,
                     action_type, config_json, status, total_planned,
                     total_success, total_failed, total_skipped, started_at,
                     finished_at, synced_at)
                VALUES (?, ?, ?, ?, ?, ?, ?::jsonb, ?, ?, ?, ?, ?, ?, ?, now())
                ON CONFLICT (run_id) DO UPDATE SET
                    campaign_name = EXCLUDED.campaign_name,
                    action_type = EXCLUDED.action_type,
                    config_json = EXCLUDED.config_json,
                    status = EXCLUDED.status,
                    total_planned = EXCLUDED.total_planned,
                    total_success = EXCLUDED.total_success,
                    total_failed = EXCLUDED.total_failed,
                    total_skipped = EXCLUDED.total_skipped,
                    started_at = EXCLUDED.started_at,
                    finished_at = EXCLUDED.finished_at,
                    synced_at = now()
                """,
                (
                    metadata["run_id"], metadata["campaign_id"],
                    metadata["run_number"], metadata["owner_key"],
                    metadata["campaign_name"], metadata["action_type"],
                    metadata["config_json"],
                    "COMPLETED" if str(metadata.get("status") or "").upper() == "COMPLETED" else "FAILED",
                    metadata["total_planned"], metadata["total_success"],
                    metadata["total_failed"], metadata["total_skipped"],
                    metadata["started_at"], metadata["finished_at"],
                ),
            )
            with self._lock:
                self._cloud_ready.add(metadata["run_id"])
            return True
        except Exception:
            logger.warning("Cannot write Module 7 run summary to PostgreSQL", exc_info=True)
            return False

    def _update_cloud_run_counters(self, metadata: dict[str, Any]) -> bool:
        """Update run counters and status without rewriting config_json (keeps HOT updates)."""
        try:
            self._db().execute(
                """
                UPDATE group_spam_runs
                SET status = ?,
                    total_planned = ?,
                    total_success = ?,
                    total_failed = ?,
                    total_skipped = ?,
                    started_at = ?,
                    finished_at = ?,
                    synced_at = now()
                WHERE run_id = ?
                """,
                (
                    "COMPLETED" if str(metadata.get("status") or "").upper() == "COMPLETED" else "FAILED",
                    metadata["total_planned"],
                    metadata["total_success"],
                    metadata["total_failed"],
                    metadata["total_skipped"],
                    metadata["started_at"],
                    metadata["finished_at"],
                    metadata["run_id"],
                ),
            )
            return True
        except Exception:
            logger.warning("Cannot update Module 7 run counters in PostgreSQL", exc_info=True)
            return False

    def _ensure_cloud_run(self, metadata: dict[str, Any]) -> bool:
        if not self._upsert_cloud_campaign(metadata):
            return False
        return self._upsert_cloud_run(metadata)

    @staticmethod
    def _campaign_status(value: Any) -> str:
        status = str(value or "QUEUED").upper()
        allowed = {
            "DRAFT", "QUEUED", "RUNNING", "PAUSED", "STOPPING", "STOPPED",
            "SCHEDULED", "COMPLETED", "FAILED",
        }
        return status if status in allowed else "FAILED"

    def update_run(
        self,
        run_id: str,
        *,
        status: str,
        total_planned: int,
        total_success: int,
        total_failed: int,
        total_skipped: int,
        started_at: str | None,
        finished_at: str | None,
        config: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            metadata = self._runs.get(run_id)
            cloud_ready = run_id in self._cloud_ready
            if metadata:
                metadata = {
                    **metadata,
                    "status": status,
                    "total_planned": total_planned,
                    "total_success": total_success,
                    "total_failed": total_failed,
                    "total_skipped": total_skipped,
                    "started_at": started_at,
                    "finished_at": finished_at,
                }
                if config is not None:
                    metadata["config_json"] = json.dumps(config, ensure_ascii=False, default=str)
                self._runs[run_id] = metadata

        if metadata:
            try:
                self._db().execute(
                    "UPDATE group_spam_campaigns SET status = ?, updated_at = now() "
                    "WHERE campaign_id = ? AND owner_key = ?",
                    (self._campaign_status(status), metadata["campaign_id"], metadata["owner_key"]),
                )
            except Exception:
                logger.warning("Cannot update Module 7 campaign status in PostgreSQL", exc_info=True)
            if cloud_ready:
                if config is not None:
                    self._upsert_cloud_run(metadata)
                else:
                    self._update_cloud_run_counters(metadata)
            else:
                self._ensure_cloud_run(metadata)

    def record_task(self, run_id: str, item: dict[str, Any]) -> bool:
        with self._lock:
            metadata = self._runs.get(run_id)
            cloud_ready = run_id in self._cloud_ready
        if not metadata:
            return False
        if not cloud_ready and not self._ensure_cloud_run(metadata):
            return False
        try:
            self._db().execute(
                """
                INSERT INTO group_spam_logs
                    (log_id, run_id, campaign_id, owner_key, action_type, account_uid,
                     account_name, group_key, group_name, group_url, content,
                     status, result_message, error_code, error_detail,
                     result_url, finished_at, synced_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, now())
                ON CONFLICT (log_id) DO UPDATE SET
                    status = EXCLUDED.status,
                    result_message = EXCLUDED.result_message,
                    error_code = EXCLUDED.error_code,
                    error_detail = EXCLUDED.error_detail,
                    result_url = EXCLUDED.result_url,
                    finished_at = EXCLUDED.finished_at,
                    synced_at = now()
                """,
                (
                    item["id"], run_id, metadata["campaign_id"], metadata["owner_key"],
                    metadata["action_type"], item["account_uid"], item.get("account_name"),
                    item["group_key"], item.get("group_name"), item["group_url"],
                    item.get("content"), item["status"], item.get("message"),
                    item.get("error_code"), item.get("error_detail"), item.get("result_url"),
                    item.get("finished_at") or datetime.now(timezone.utc).isoformat(timespec="seconds"),
                ),
            )
            return True
        except Exception:
            logger.warning("Cannot write Module 7 task outcome to PostgreSQL", exc_info=True)
            return False

    def record_group_membership(
        self,
        *,
        owner: str | None,
        account_uid: str,
        group_key: str,
        group_name: str | None,
        group_url: str,
        status: str,
        search_keyword: str | None,
        campaign_id: str | None,
    ) -> None:
        """Upsert a confirmed or pending membership state for one account/group."""
        normalized_status = str(status or "").strip().upper()
        if normalized_status not in {"JOINED", "PENDING_APPROVAL"}:
            return
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        requested_at = now_iso if normalized_status == "PENDING_APPROVAL" else None
        joined_at = now_iso if normalized_status == "JOINED" else None
        try:
            self._db().execute(
                """
                INSERT INTO group_spam_account_groups
                    (owner_key, account_uid, group_key, group_name, group_url,
                     status, search_keyword, campaign_id, requested_at, joined_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, now())
                ON CONFLICT (owner_key, account_uid, group_key) DO UPDATE SET
                    group_name = COALESCE(EXCLUDED.group_name, group_spam_account_groups.group_name),
                    group_url = EXCLUDED.group_url,
                    status = CASE
                        WHEN group_spam_account_groups.status = 'JOINED'
                         AND EXCLUDED.status = 'PENDING_APPROVAL' THEN 'JOINED'
                        ELSE EXCLUDED.status
                    END,
                    search_keyword = COALESCE(EXCLUDED.search_keyword, group_spam_account_groups.search_keyword),
                    campaign_id = COALESCE(EXCLUDED.campaign_id, group_spam_account_groups.campaign_id),
                    requested_at = COALESCE(EXCLUDED.requested_at, group_spam_account_groups.requested_at),
                    joined_at = COALESCE(EXCLUDED.joined_at, group_spam_account_groups.joined_at),
                    updated_at = now()
                """,
                (
                    owner or "", account_uid, group_key, group_name, group_url,
                    normalized_status, search_keyword, campaign_id, requested_at, joined_at,
                ),
            )
        except Exception:
            logger.warning("Cannot write Module 7 group membership to PostgreSQL", exc_info=True)

    def load_pending_scheduled_runs(self) -> list[dict[str, Any]]:
        """Load unfinished runs configured with schedule_times for startup recovery."""
        try:
            rows = self._db().fetch_all(
                """
                SELECT r.run_id, r.campaign_id, r.run_number, r.owner_key, r.campaign_name,
                       r.action_type, r.config_json, r.started_at
                FROM group_spam_runs r
                WHERE r.finished_at IS NULL
                  AND r.status <> 'COMPLETED'
                  AND jsonb_typeof(r.config_json -> 'settings' -> 'schedule_times') = 'array'
                  AND jsonb_array_length(r.config_json -> 'settings' -> 'schedule_times') > 0
                ORDER BY r.synced_at ASC
                """
            )
        except Exception:
            logger.warning("Cannot load pending Module 7 scheduled runs from PostgreSQL", exc_info=True)
            return []
        pending: list[dict[str, Any]] = []
        for row in rows or []:
            item = dict(row)
            raw_config = item.get("config_json")
            if isinstance(raw_config, str):
                try:
                    raw_config = json.loads(raw_config)
                except Exception:
                    raw_config = {}
            item["config_json"] = raw_config if isinstance(raw_config, dict) else {}
            pending.append(item)
        return pending

    def register_recovered_run(
        self,
        *,
        run_id: str,
        campaign_id: str | None,
        run_number: int,
        owner: str | None,
        campaign_name: str,
        action_type: str,
        config: dict[str, Any],
        started_at: Any = None,
    ) -> None:
        """Register a recovered scheduled run in the local store cache."""
        started_iso = started_at.isoformat() if hasattr(started_at, "isoformat") else started_at
        metadata = {
            "run_id": run_id,
            "campaign_id": campaign_id or f"camp_{run_id}",
            "run_number": int(run_number or 1),
            "owner_key": owner or "",
            "campaign_name": campaign_name,
            "description": config.get("description") if isinstance(config, dict) else None,
            "action_type": action_type,
            "config_json": config,
            "status": "SCHEDULED",
            "total_planned": 0,
            "total_success": 0,
            "total_failed": 0,
            "total_skipped": 0,
            "started_at": started_iso,
            "finished_at": None,
        }
        with self._lock:
            self._runs[run_id] = metadata
            self._cloud_ready.add(run_id)

    def mark_run_finished(self, run_id: str, *, status: str, finished_at: str) -> None:
        """Finalize an unrecovered historical run directly in PostgreSQL."""
        try:
            self._db().execute(
                """
                UPDATE group_spam_runs
                SET status = ?, finished_at = ?, synced_at = now()
                WHERE run_id = ? AND finished_at IS NULL
                """,
                (status, finished_at, run_id),
            )
        except Exception:
            logger.warning("Cannot finalize Module 7 run %s in PostgreSQL", run_id, exc_info=True)


cloud_history = CloudHistoryStore()


__all__ = ["CloudHistoryStore", "cloud_history"]
