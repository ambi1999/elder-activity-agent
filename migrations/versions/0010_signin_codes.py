"""Sign-in codes: each sign-in email also carries a 6-digit code (ADR 0036).

- signin_links.code_hash: hash of the email's 6-digit code (never the code), so
  someone can sign in by typing it, for example on a computer while reading the
  email on a phone, or in the installed app. Using the code or the link uses both.
- signin_links.code_attempts: wrong codes typed for this email address while the
  link was valid; at ``web.signin_code_attempts`` the code stops working.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-03
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

DESCRIPTIONS = {
    ("signin_links", "code_hash"): "SHA-256 hash of the user's ID and the email's 6-digit code (never the code). "
    "Empty for links made without a code.",
    ("signin_links", "code_attempts"): "Wrong codes typed while this link was valid; "
    "at web.signin_code_attempts its code stops working (the link still works).",
}


def _quote(text: str) -> str:
    """A SQL string literal. The descriptions are constants in this file, never user input."""
    return "'" + text.replace("'", "''") + "'"


def upgrade() -> None:
    """Add the code hash and the count of wrong tries."""
    op.execute("""
        ALTER TABLE signin_links
            ADD COLUMN code_hash text,
            ADD COLUMN code_attempts integer NOT NULL DEFAULT 0 CHECK (code_attempts >= 0)
    """)
    for (table, column), meaning in DESCRIPTIONS.items():
        op.execute(f"COMMENT ON COLUMN {table}.{column} IS {_quote(meaning)}")


def downgrade() -> None:
    """Remove them."""
    op.execute("ALTER TABLE signin_links DROP COLUMN code_attempts, DROP COLUMN code_hash")
