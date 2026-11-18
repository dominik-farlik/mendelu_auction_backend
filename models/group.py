from datetime import datetime
from typing import Annotated, Optional, List, TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import String, ForeignKey, DateTime, Index, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from models import Base
from models.organization import OrganizationResponse
from models.user import ManagerResponse, UserResponse

if TYPE_CHECKING:
    from models.user import User
    from models.product import Product
    from models.organization import Organization


class Group(Base):
    __tablename__ = "group"
    __table_args__ = (
        # Název musí být unikátní jen mezi nesmazanými skupinami, aby šel po smazání použít znovu.
        Index("ix_group_name_active", "name", unique=True, postgresql_where=text("deleted_at IS NULL")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    # Smazaná skupina zůstává v DB kvůli historickým aukcím, jen se skryje (soft delete).
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    manager_id: Mapped[int | None] = mapped_column(ForeignKey("user.id"))
    organization_id: Mapped[int | None] = mapped_column(
        ForeignKey("organization.id", ondelete="SET NULL"),
        index=True
    )

    manager: Mapped[Optional["User"]] = relationship(back_populates="managed_groups")
    organization: Mapped[Optional["Organization"]] = relationship(back_populates="groups")
    members: Mapped[List["User"]] = relationship(
        secondary="user_group",
        back_populates="groups"
    )
    # Bez kaskádového mazání: aukce musí přežít i smazání skupiny.
    products: Mapped[List["Product"]] = relationship(back_populates="group")


GroupName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]


class GroupBase(BaseModel):
    id: int | None = None
    name: str
    organization_id: int | None = None


class GroupWithOrganization(GroupBase):
    organization: OrganizationResponse | None = None

    model_config = ConfigDict(from_attributes=True)


class GroupCreate(GroupBase):
    name: GroupName


class GroupUpdate(BaseModel):
    name: GroupName | None = None
    organization_id: int | None = None
    manager_id: int | None = None


class GroupResponse(GroupWithOrganization):
    members: List[UserResponse] | None = None
    manager: ManagerResponse
    created_at: datetime


class AddMember(BaseModel):
    email: str
