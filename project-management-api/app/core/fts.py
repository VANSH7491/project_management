"""Full-text-search trigger DDL, shared by the Alembic migration and tests."""
from __future__ import annotations

ISSUE_TSV_FUNCTION = """
CREATE OR REPLACE FUNCTION issues_tsv_refresh() RETURNS trigger AS $$
BEGIN
    NEW.search_vector :=
        setweight(to_tsvector('english', coalesce(NEW.title, '')), 'A') ||
        setweight(to_tsvector('english', coalesce(NEW.description, '')), 'B') ||
        setweight(to_tsvector('english', coalesce(
            (SELECT string_agg(content, ' ') FROM comments WHERE issue_id = NEW.id), '')), 'C');
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

ISSUE_TSV_TRIGGER = """
CREATE TRIGGER issues_tsv_trigger
BEFORE INSERT OR UPDATE OF title, description ON issues
FOR EACH ROW EXECUTE FUNCTION issues_tsv_refresh();
"""

COMMENT_TSV_FUNCTION = """
CREATE OR REPLACE FUNCTION comments_tsv_refresh() RETURNS trigger AS $$
DECLARE
    target_issue uuid := COALESCE(NEW.issue_id, OLD.issue_id);
BEGIN
    UPDATE issues SET search_vector =
        setweight(to_tsvector('english', coalesce(title, '')), 'A') ||
        setweight(to_tsvector('english', coalesce(description, '')), 'B') ||
        setweight(to_tsvector('english', coalesce(
            (SELECT string_agg(content, ' ') FROM comments WHERE issue_id = target_issue), '')), 'C')
    WHERE id = target_issue;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;
"""

COMMENT_TSV_TRIGGER = """
CREATE TRIGGER comments_tsv_trigger
AFTER INSERT OR UPDATE OF content OR DELETE ON comments
FOR EACH ROW EXECUTE FUNCTION comments_tsv_refresh();
"""

CREATE_STATEMENTS = [
    ISSUE_TSV_FUNCTION,
    ISSUE_TSV_TRIGGER,
    COMMENT_TSV_FUNCTION,
    COMMENT_TSV_TRIGGER,
]

DROP_STATEMENTS = [
    "DROP TRIGGER IF EXISTS comments_tsv_trigger ON comments;",
    "DROP FUNCTION IF EXISTS comments_tsv_refresh();",
    "DROP TRIGGER IF EXISTS issues_tsv_trigger ON issues;",
    "DROP FUNCTION IF EXISTS issues_tsv_refresh();",
]
