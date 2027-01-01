"""Initial multi-workspace ShortsPilot AI SaaS schema.

Revision ID: 0001_initial_saas
Revises:
Create Date: 2026-12-31
"""

from alembic import op

import backend.models  # noqa: F401
from backend.database import Base

revision = "0001_initial_saas"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
