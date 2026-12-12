"""Lock historical progress selections that already produced a report."""

from alembic import op

revision = "20261130_0024"
down_revision = "20261130_0023"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        WITH consumed AS (
            SELECT DISTINCT ON (source.id)
                source.id,
                result.created_at AS confirmed_at,
                result.payload_json->'progress'->'reports' AS selected_requests
            FROM chat_messages AS source
            JOIN chat_messages AS result
                ON result.session_id = source.session_id
                AND result.payload_json->'progress'->>'source_message_id' = source.id::text
                AND result.payload_json->>'kind' = 'PROCUREMENT_PROGRESS'
                AND result.payload_json->'progress'->>'phase' = 'REPORT'
                AND result.sender = 'ASSISTANT'
            WHERE source.payload_json->>'kind' = 'PROCUREMENT_PROGRESS'
                AND source.payload_json->'progress'->>'phase' = 'SELECT'
                AND source.sender = 'ASSISTANT'
                AND source.status = 'COMPLETED'
            ORDER BY source.id, result.created_at, result.id
        )
        UPDATE chat_messages AS source
        SET status = 'CONFIRMED',
            payload_json = jsonb_set(source.payload_json::jsonb, '{progress}',
                (source.payload_json->'progress')::jsonb || jsonb_build_object(
                    'selected_requests', consumed.selected_requests,
                    'selection_confirmed_at', consumed.confirmed_at
                ))
        FROM consumed
        WHERE source.id = consumed.id
    """)


def downgrade():
    # Consumed user actions must stay consumed; reversing this migration does not reopen them.
    pass
