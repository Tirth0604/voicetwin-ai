"""hnsw index on chunk embeddings

Revision ID: c9e44b1cd788
Revises: 1d5946911933
Create Date: 2026-12-10 18:08:00.321384

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c9e44b1cd788'
down_revision: Union[str, Sequence[str], None] = '1d5946911933'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("CREATE INDEX ix_chunks_embedding_hnsw ON document_chunks "
               "USING hnsw (embedding vector_cosine_ops)")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP INDEX IF EXISTS ix_chunks_embedding_hnsw")
