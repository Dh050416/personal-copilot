"""Add planning closed loop, preference vectors, admin role and system settings."""

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

from alembic import op

revision = '9f3b7c1d2e40'
down_revision = '52da146a0310'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # P1：角色字段；最早注册的已有用户提升为管理员
    op.add_column('users', sa.Column('role', sa.String(length=16), nullable=False, server_default='user'))
    op.execute("UPDATE users SET role = 'admin' WHERE id = (SELECT MIN(id) FROM users)")

    # P0：规划主表
    op.create_table(
        'personal_plans',
        sa.Column('goal_id', sa.BigInteger(), nullable=True),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('raw_input', sa.Text(), nullable=False),
        sa.Column('requirement', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('draft_items', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('source', sa.String(length=16), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('draft','active','completed','archived')", name='ck_personal_plan_status'),
        sa.ForeignKeyConstraint(['user_id', 'goal_id'], ['personal_goals.user_id', 'personal_goals.id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'id', name='uq_personal_plan_owner'),
    )
    op.create_index('ix_personal_plan_owner_updated', 'personal_plans', ['user_id', 'updated_at'])

    # P0：重规划留痕
    op.create_table(
        'personal_plan_revisions',
        sa.Column('plan_id', sa.BigInteger(), nullable=False),
        sa.Column('trigger', sa.String(length=16), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('before_snapshot', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('after_snapshot', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('applied_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.CheckConstraint("status IN ('proposed','applied','dismissed')",
                           name='ck_personal_plan_revision_status'),
        sa.CheckConstraint("trigger IN ('manual','overdue','risk','review')",
                           name='ck_personal_plan_revision_trigger'),
        sa.ForeignKeyConstraint(['user_id', 'plan_id'], ['personal_plans.user_id', 'personal_plans.id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_personal_plan_revision_owner_plan', 'personal_plan_revisions',
                    ['user_id', 'plan_id', 'created_at'])

    # P0：偏好向量记忆
    op.create_table(
        'personal_preferences',
        sa.Column('category', sa.String(length=32), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('content_hash', sa.String(length=64), nullable=False),
        sa.Column('source', sa.String(length=24), nullable=False),
        sa.Column('source_id', sa.BigInteger(), nullable=True),
        sa.Column('confidence', sa.Float(), nullable=False),
        sa.Column('embedding', Vector(4096), nullable=True),
        sa.Column('embedding_model', sa.String(length=128), nullable=True),
        sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("category IN ('time','priority','style','avoidance','habit','other')",
                           name='ck_personal_preference_category'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'content_hash', name='uq_personal_preference_content'),
    )
    op.create_index('ix_personal_preference_owner_updated', 'personal_preferences', ['user_id', 'updated_at'])
    op.create_index('ix_personal_preference_owner_category', 'personal_preferences', ['user_id', 'category'])

    # P1：系统配置
    op.create_table(
        'system_settings',
        sa.Column('key', sa.String(length=64), nullable=False),
        sa.Column('value', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('updated_by', sa.Integer(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('key'),
    )

    # P0：个人任务增加规划/子任务/时间节点字段
    op.add_column('personal_tasks', sa.Column('plan_id', sa.BigInteger(), nullable=True))
    op.add_column('personal_tasks', sa.Column('parent_task_id', sa.BigInteger(), nullable=True))
    op.add_column('personal_tasks', sa.Column('position', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('personal_tasks', sa.Column('estimate_minutes', sa.Integer(), nullable=True))
    op.add_column('personal_tasks', sa.Column('scheduled_start', sa.DateTime(timezone=True), nullable=True))
    op.add_column('personal_tasks', sa.Column('scheduled_end', sa.DateTime(timezone=True), nullable=True))
    op.create_index('ix_personal_task_owner_plan', 'personal_tasks', ['user_id', 'plan_id'])
    op.create_index('ix_personal_task_owner_parent', 'personal_tasks', ['user_id', 'parent_task_id'])
    op.create_foreign_key('fk_personal_task_plan_owner', 'personal_tasks', 'personal_plans',
                          ['user_id', 'plan_id'], ['user_id', 'id'])


def downgrade() -> None:
    op.drop_constraint('fk_personal_task_plan_owner', 'personal_tasks', type_='foreignkey')
    op.drop_index('ix_personal_task_owner_parent', table_name='personal_tasks')
    op.drop_index('ix_personal_task_owner_plan', table_name='personal_tasks')
    op.drop_column('personal_tasks', 'scheduled_end')
    op.drop_column('personal_tasks', 'scheduled_start')
    op.drop_column('personal_tasks', 'estimate_minutes')
    op.drop_column('personal_tasks', 'position')
    op.drop_column('personal_tasks', 'parent_task_id')
    op.drop_column('personal_tasks', 'plan_id')
    op.drop_table('system_settings')
    op.drop_index('ix_personal_preference_owner_category', table_name='personal_preferences')
    op.drop_index('ix_personal_preference_owner_updated', table_name='personal_preferences')
    op.drop_table('personal_preferences')
    op.drop_index('ix_personal_plan_revision_owner_plan', table_name='personal_plan_revisions')
    op.drop_table('personal_plan_revisions')
    op.drop_index('ix_personal_plan_owner_updated', table_name='personal_plans')
    op.drop_table('personal_plans')
    op.drop_column('users', 'role')
