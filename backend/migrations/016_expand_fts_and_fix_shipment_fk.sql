-- Up Migration
--
-- 1. Align PostgreSQL foreign keys with SQLAlchemy ORM models: shipment_id
--    on chat/assistant tables stores document_uploads.id (invoice_document_id)
--    or an unbound UUID, not customs_audit_workflows.id.
ALTER TABLE chat_conversations
    DROP CONSTRAINT IF EXISTS chat_conversations_shipment_id_fkey;
ALTER TABLE assistant_conversations
    DROP CONSTRAINT IF EXISTS assistant_conversations_shipment_id_fkey;
ALTER TABLE shipment_document_chunks
    DROP CONSTRAINT IF EXISTS shipment_document_chunks_shipment_id_fkey;

-- 2. Expand regulatory_chunks.search_vector to index source_document,
--    sro_number, section, and text together (matching Python BM25 parity).
DROP INDEX IF EXISTS ix_regulatory_chunks_search_vector;
ALTER TABLE regulatory_chunks DROP COLUMN IF EXISTS search_vector;
ALTER TABLE regulatory_chunks
    ADD COLUMN search_vector tsvector
    GENERATED ALWAYS AS (
        to_tsvector(
            'english',
            coalesce(source_document, '') || ' ' ||
            coalesce(sro_number, '') || ' ' ||
            coalesce(section, '') || ' ' ||
            coalesce(text, '')
        )
    ) STORED;
CREATE INDEX IF NOT EXISTS ix_regulatory_chunks_search_vector
    ON regulatory_chunks USING GIN (search_vector);

-- Down Migration
DROP INDEX IF EXISTS ix_regulatory_chunks_search_vector;
ALTER TABLE regulatory_chunks DROP COLUMN IF EXISTS search_vector;
ALTER TABLE regulatory_chunks
    ADD COLUMN search_vector tsvector
    GENERATED ALWAYS AS (to_tsvector('english', text)) STORED;
CREATE INDEX IF NOT EXISTS ix_regulatory_chunks_search_vector
    ON regulatory_chunks USING GIN (search_vector);
