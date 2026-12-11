"""perf indexes on activity, version, test_case, blueprint

Revision ID: a3f1perfindx
Revises: 122bd4cb7fe2
Create Date: 2026-12-12 00:00:00.000000

Backs the GROUP BY batching added to BlueprintService.get_dashboard /
get_all and the batched blueprint/version lookups in /dashboard/activities.
Every index here covers a WHERE/GROUP BY column on a hot user-scoped
dashboard query.

All indexes are created idempotently with IF NOT EXISTS so a re-run or a
fresh DB that already matches is a no-op.
"""
from typing import Sequence, Union

from alembic import op


revision: str = "a3f1perfindx"
down_revision: Union[str, Sequence[str], None] = "122bd4cb7fe2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # activity.blueprint_id / activity.version_id: nullable foreign-key-ish
    # columns we GROUP BY in the dashboard and batch-select by id in the
    # activities feed. Both are unindexed in the base schema.
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_activity_blueprint_id ON activity (blueprint_id)'
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_activity_version_id ON activity (version_id)'
    )
    # Dashboard activity feed: WHERE user_id = ? ORDER BY created_at DESC.
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_activity_user_created ON activity (user_id, created_at DESC)'
    )
    # Regression list and clearing filter on event_type too.
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_activity_event_type ON activity (event_type)'
    )

    # Blueprint ordering on the dashboard is pinned first, then by pin time,
    # then by creation. Composite index covers the full sort.
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_blueprint_user_pin_sort '
        'ON blueprint (user_id, is_pinned DESC, pinned_at DESC, created_at DESC)'
    )

    # Version ownership checks (e.g. compare routes) hit user_id + blueprint_id
    # together constantly; the single-column indexes already exist but the
    # pair comes up enough to justify a composite.
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_version_user_blueprint '
        'ON version (user_id, blueprint_id)'
    )


def downgrade() -> None:
    op.execute('DROP INDEX IF EXISTS ix_version_user_blueprint')
    op.execute('DROP INDEX IF EXISTS ix_blueprint_user_pin_sort')
    op.execute('DROP INDEX IF EXISTS ix_activity_event_type')
    op.execute('DROP INDEX IF EXISTS ix_activity_user_created')
    op.execute('DROP INDEX IF EXISTS ix_activity_version_id')
    op.execute('DROP INDEX IF EXISTS ix_activity_blueprint_id')
