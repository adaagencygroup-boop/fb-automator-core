from sqlalchemy.orm import Session
from sqlalchemy import text
from typing import Optional
from modules.module_06_omnichannel_chat.models import Account
from modules.module_06_omnichannel_chat.schemas import AccountCreate

class AccountRepository:
    def __init__(self, db: Session):
        self.db = db

    def get_by_facebook_user_id(self, facebook_user_id: str) -> Optional[Account]:
        """Query Facebook User Account from database using the facebook_user_id."""
        return self.db.query(Account).filter(Account.facebook_user_id == facebook_user_id).first()

    def _ensure_system_user_exists(self, system_user_id: int) -> None:
        """Đảm bảo system_user_id từ module_auth (bảng users) tồn tại trong bảng system_users để không vi phạm FK."""
        self.db.execute(
            text("""
                INSERT INTO system_users (id, email, hashed_password, full_name, role, status)
                VALUES (:uid, :email, 'managed_by_module_auth', :name, 'customer', 'active')
                ON CONFLICT (id) DO NOTHING
            """),
            {
                "uid": system_user_id,
                "email": f"user_{system_user_id}@facebook-automator.local",
                "name": f"User {system_user_id}",
            },
        )

    def create_or_update_account(self, account_in: AccountCreate) -> Account:
        """Create or update a Facebook User Account."""
        self._ensure_system_user_exists(account_in.system_user_id)
        account = self.get_by_facebook_user_id(account_in.facebook_user_id)
        if account:
            account.name = account_in.name
            account.user_access_token = account_in.user_access_token
            account.system_user_id = account_in.system_user_id
        else:
            account = Account(
                facebook_user_id=account_in.facebook_user_id,
                name=account_in.name,
                system_user_id=account_in.system_user_id,
                user_access_token=account_in.user_access_token
            )
            self.db.add(account)
        self.db.commit()
        self.db.refresh(account)
        return account

    upsert = create_or_update_account

    def update_long_lived_token(self, facebook_user_id: str, long_lived_token: str) -> Optional[Account]:
        """Updates the account's long-lived access token."""
        account = self.get_by_facebook_user_id(facebook_user_id)
        if account:
            account.user_access_token_long_lived = long_lived_token
            self.db.commit()
            self.db.refresh(account)
        return account
