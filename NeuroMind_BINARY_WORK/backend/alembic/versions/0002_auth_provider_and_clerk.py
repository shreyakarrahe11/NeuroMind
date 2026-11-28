from alembic import op
import sqlalchemy as sa

revision = "0002_auth_provider_and_clerk"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"]: column for column in inspector.get_columns("users")}
    indexes = {index["name"] for index in inspector.get_indexes("users")}
    alterations = []

    # Add new fields as nullable first so existing rows can be backfilled before
    # enforcing the current non-null contract. Server defaults are removed after
    # the backfill to match the ORM schema.
    if "auth_provider" not in columns:
        op.add_column(
            "users",
            sa.Column("auth_provider", sa.String(length=20), nullable=True, server_default="local"),
        )
        alterations.append(("auth_provider", sa.String(length=20), {"nullable": False, "server_default": None}))
    else:
        info = columns["auth_provider"]
        changes = {}
        if info.get("nullable", True):
            changes["nullable"] = False
        if info.get("default") is not None:
            changes["server_default"] = None
        if changes:
            alterations.append(("auth_provider", sa.String(length=20), changes))

    if "clerk_user_id" not in columns:
        op.add_column("users", sa.Column("clerk_user_id", sa.String(length=255), nullable=True))

    if "account_status" not in columns:
        op.add_column(
            "users",
            sa.Column("account_status", sa.String(length=30), nullable=True, server_default="ACTIVE"),
        )
        alterations.append(("account_status", sa.String(length=30), {"nullable": False, "server_default": None}))
    else:
        info = columns["account_status"]
        changes = {}
        if info.get("nullable", True):
            changes["nullable"] = False
        if info.get("default") is not None:
            changes["server_default"] = None
        if changes:
            alterations.append(("account_status", sa.String(length=30), changes))

    # password_hash must be nullable for Clerk patients. Do not issue an ALTER
    # on fresh schemas where 0001 already created the column correctly.
    password_column = columns.get("password_hash")
    if password_column and not password_column.get("nullable", False):
        alterations.append(("password_hash", sa.Text(), {"nullable": True}))

    # Backfill any legacy rows before applying non-null constraints. Newly added
    # columns have a temporary server default so existing records get a value.
    op.execute(sa.text("UPDATE users SET auth_provider = 'local' WHERE auth_provider IS NULL"))
    op.execute(sa.text("UPDATE users SET account_status = 'ACTIVE' WHERE account_status IS NULL"))

    if alterations:
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table("users") as batch:
                for column_name, column_type, changes in alterations:
                    batch.alter_column(column_name, existing_type=column_type, **changes)
        else:
            for column_name, column_type, changes in alterations:
                op.alter_column("users", column_name, existing_type=column_type, **changes)

    # Ensure the unique index exists even if a partially migrated database
    # already had the column but not its index.
    if "ix_users_clerk_user_id" not in indexes:
        op.create_index("ix_users_clerk_user_id", "users", ["clerk_user_id"], unique=True)


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns("users")}
    if "account_status" in cols:
        op.drop_column("users", "account_status")
    if "clerk_user_id" in cols:
        try:
            op.drop_index("ix_users_clerk_user_id", table_name="users")
        except Exception:
            pass
        op.drop_column("users", "clerk_user_id")
    if "auth_provider" in cols:
        op.drop_column("users", "auth_provider")
    op.alter_column("users", "password_hash", existing_type=sa.Text(), nullable=False)
