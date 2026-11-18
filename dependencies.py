from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status, Cookie
from jwt import InvalidTokenError
from sqlalchemy.orm import Session

import config
from config import get_settings
from database import get_db
from models import User, Group
from models.role import RoleEnum
from routers.auth import get_current_user, TokenData, get_user


class RoleChecker:
    def __init__(self, allowed_roles: list[RoleEnum]):
        self.allowed_roles = allowed_roles

    def __call__(self, current_user: Annotated[User, Depends(get_current_user)]):
        if not current_user.role or current_user.role.name not in self.allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Nemáte dostatečná oprávnění pro tuto akci."
            )
        return current_user


def is_manager(user: User | None) -> bool:
    return bool(user and user.role and user.role.name == RoleEnum.MANAGER)


def is_editor_or_manager(user: User | None) -> bool:
    return bool(user and user.role and user.role.name in (RoleEnum.EDITOR, RoleEnum.MANAGER))


def ensure_group_access(user: User, group_id: int) -> None:
    """Manažer smí do všech skupin, editor jen do skupin, jejichž je členem."""
    if is_manager(user):
        return
    if not any(group.id == group_id for group in user.groups):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="K této skupině nemáte přístup."
        )


def get_active_group_or_404(db: Session, group_id: int) -> Group:
    """Vrátí nesmazanou skupinu, jinak 404 (smazané skupiny existují jen kvůli historickým aukcím)."""
    group = db.get(Group, group_id)
    if not group or group.deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Skupina s ID {group_id} nebyla nalezena."
        )
    return group


def ensure_group_admin(user: User, group: Group) -> None:
    """Název změnit a skupinu smazat smí jen její správce nebo uživatel s rolí manažer."""
    if is_manager(user) or group.manager_id == user.id:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Skupinu může upravit jen její správce nebo manažer."
    )


async def get_current_user_optional(
        access_token: Annotated[str | None, Cookie()] = None,
        db: Session = Depends(get_db),
        settings: config.Settings = Depends(get_settings)
):
    if not access_token:
        return None

    try:
        payload = jwt.decode(access_token, settings.SECRET_KEY, algorithms=[settings.PASSWORD_ALGORITHM])
        email = payload.get("sub")
        if email is None:
            return None
        token_data = TokenData(email=email)
    except InvalidTokenError:
        return None

    user = get_user(db, token_data.email)
    if user is None:
        return None
    return user