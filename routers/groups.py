from datetime import datetime, UTC
from typing import Annotated, List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, exists
from sqlalchemy.orm import Session

from database import get_db
from dependencies import RoleChecker, ensure_group_access, get_active_group_or_404, ensure_group_admin, is_manager
from models import Group, Organization, Order
from models.group import GroupResponse, GroupCreate, GroupUpdate, AddMember
from models.order import OrderStatus
from models.product import Product, Status
from models.role import RoleEnum
from routers.auth import get_current_user
from models.user import User

router = APIRouter(prefix="/groups", tags=["Groups"])


def ensure_organization_exists(db: Session, organization_id: int | None) -> None:
    if organization_id is not None and not db.get(Organization, organization_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Organizace s ID {organization_id} neexistuje."
        )

def ensure_name_available(db: Session, name: str) -> None:
    taken = db.scalar(select(Group.id).where(Group.name == name, Group.deleted_at.is_(None)))
    if taken:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Skupina s tímto názvem již existuje"
        )


allow_only_manager = RoleChecker([RoleEnum.MANAGER])
allow_editor_or_manager = RoleChecker([RoleEnum.EDITOR, RoleEnum.MANAGER])


@router.get("/", response_model=List[GroupResponse], dependencies=[Depends(allow_only_manager)])
async def get_groups(db: Session = Depends(get_db)):
    """Vrátí seznam všech skupin (pouze pro managery/adminy)."""
    statement = select(Group).where(Group.deleted_at.is_(None))
    groups = db.scalars(statement).all()
    return groups


@router.get("/my", response_model=List[GroupResponse])
async def get_user_groups(
        current_user: Annotated[User, Depends(get_current_user)],
):
    """Vrátí seznam skupin, kterých je aktuální přihlášený uživatel členem."""
    return [group for group in current_user.groups if group.deleted_at is None]


@router.get("/{group_id}", response_model=GroupResponse)
async def get_group(
        group_id: int,
        current_user: Annotated[User, Depends(allow_editor_or_manager)],
        db: Session = Depends(get_db),
):
    """Vrátí detail konkrétní skupiny podle ID."""
    ensure_group_access(current_user, group_id)
    return get_active_group_or_404(db, group_id)


@router.post("/", response_model=GroupResponse, status_code=status.HTTP_201_CREATED)
async def create_group(
        group_data: GroupCreate,
        current_user: Annotated[User, Depends(allow_only_manager)],
        db: Session = Depends(get_db),
):
    """Vytvoří novou skupinu."""
    ensure_name_available(db, group_data.name)
    ensure_organization_exists(db, group_data.organization_id)

    new_group = Group(
        name=group_data.name,
        organization_id=group_data.organization_id,
        manager_id=current_user.id
    )

    current_user.groups.append(new_group)

    db.add(new_group)
    db.commit()
    db.refresh(new_group)
    return new_group


@router.patch("/{group_id}", response_model=GroupResponse)
async def update_group(
        group_id: int,
        group_data: GroupUpdate,
        current_user: Annotated[User, Depends(allow_editor_or_manager)],
        db: Session = Depends(get_db),
):
    """Aktualizuje skupinu. Název smí změnit správce skupiny i manažer, organizaci a správce jen manažer."""
    group = get_active_group_or_404(db, group_id)
    ensure_group_admin(current_user, group)

    update_data = group_data.model_dump(exclude_unset=True)
    if update_data.get("name") is None:
        update_data.pop("name", None)

    if not is_manager(current_user) and update_data.keys() - {"name"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organizaci a správce skupiny může měnit jen manažer."
        )

    new_name = update_data.get("name")
    if new_name and new_name != group.name:
        ensure_name_available(db, new_name)

    if "organization_id" in update_data:
        ensure_organization_exists(db, update_data["organization_id"])

    new_manager_id = update_data.get("manager_id")
    if new_manager_id is not None:
        new_manager = db.get(User, new_manager_id)
        if not new_manager or new_manager.role.name != RoleEnum.MANAGER:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Správcem skupiny může být jen existující uživatel s rolí manažer."
            )

    for key, value in update_data.items():
        setattr(group, key, value)

    db.commit()
    db.refresh(group)
    return group


@router.post("/{group_id}/members", status_code=status.HTTP_200_OK)
async def add_member_to_group(
        group_id: int,
        member_data: AddMember,
        current_user: Annotated[User, Depends(allow_editor_or_manager)],
        db: Session = Depends(get_db),
):
    """Přidá existujícího uživatele do skupiny podle jeho e-mailu."""
    ensure_group_access(current_user, group_id)
    group = get_active_group_or_404(db, group_id)

    user_to_add: User | None = db.scalar(select(User).where(User.email == member_data.email))
    if not user_to_add:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Uživatel s e-mailem '{member_data.email}' nebyl nalezen"
        )

    if user_to_add.role.name not in (RoleEnum.EDITOR, RoleEnum.MANAGER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Uživatel nemá dostatečné oprávnění pro přidání do skupiny."
        )

    if group in user_to_add.groups:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tento uživatel je již členem dané skupiny"
        )

    group.members.append(user_to_add)
    db.commit()
    db.refresh(group)

    return {"message": "Uživatel byl úspěšně přidán do skupiny."}


@router.delete("/{group_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member_from_group(
        group_id: int,
        user_id: int,
        current_user: Annotated[User, Depends(allow_editor_or_manager)],
        db: Session = Depends(get_db),
):
    """Odebere člena ze skupiny. Smí správce skupiny nebo manažer; správce samotného odebrat nejde."""
    group = get_active_group_or_404(db, group_id)
    ensure_group_admin(current_user, group)

    member = next((m for m in group.members if m.id == user_id), None)
    if not member:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Uživatel není členem této skupiny."
        )

    if member.id == group.manager_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Správce skupiny nelze odebrat. Nejdřív nastavte jiného správce."
        )

    group.members.remove(member)
    db.commit()
    return None


# Aukce, které ještě běží, čekají na schválení nebo na start, případně čekají na nabídnutí dalšímu dražiteli.
ACTIVE_PRODUCT_STATUSES = (Status.PENDING, Status.APPROVED)
# Objednávky, u kterých se ještě čeká na platbu nebo na její potvrzení skupinou.
OPEN_ORDER_STATUSES = (OrderStatus.PENDING, OrderStatus.PROCESSING)


@router.delete("/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_group(
        group_id: int,
        current_user: Annotated[User, Depends(allow_editor_or_manager)],
        db: Session = Depends(get_db),
):
    """
    Smaže skupinu (soft delete). Skupina nesmí mít aktivní aukce ani nevyřízené objednávky.
    Proběhlé aukce zůstanou zachované i s názvem a organizací skupiny, jen skupina zmizí z přehledů.
    """
    group = get_active_group_or_404(db, group_id)
    ensure_group_admin(current_user, group)

    has_active_auctions = db.scalar(select(exists().where(
        Product.group_id == group.id,
        Product.status.in_(ACTIVE_PRODUCT_STATUSES),
    )))
    if has_active_auctions:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Skupinu nelze smazat, protože v ní jsou aktivní nebo neschválené aukce. "
                   "Nejdřív je ukončete nebo zrušte."
        )

    has_open_orders = db.scalar(select(exists().where(
        Order.product_id == Product.id,
        Product.group_id == group.id,
        Order.status.in_(OPEN_ORDER_STATUSES),
    )))
    if has_open_orders:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Skupinu nelze smazat, protože v ní jsou nevyřízené objednávky (čekají na platbu "
                   "nebo na její potvrzení)."
        )

    group.deleted_at = datetime.now(UTC)
    # Členové ztratí přístup, skupina už se jim nebude zobrazovat.
    group.members.clear()
    db.commit()
    return None
