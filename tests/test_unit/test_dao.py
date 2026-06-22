"""
DAO 层单元测试

覆盖: ReviewTaskDAO、DocumentDAO、RuleDAO、ExternalRuleDAO
所有数据库操作通过 mock_pool fixture 完全 mock
"""

import pytest
from unittest.mock import MagicMock, patch
from contextlib import contextmanager


# ── Fixtures ────────────────────────────────────────────────


@pytest.fixture
def db():
    """提供 mock 的 pool、conn、cursor"""
    mock_cursor = MagicMock()
    mock_cursor.__enter__ = MagicMock(return_value=mock_cursor)
    mock_cursor.__exit__ = MagicMock(return_value=False)

    mock_conn = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    mock_conn.__enter__ = MagicMock(return_value=mock_conn)
    mock_conn.__exit__ = MagicMock(return_value=False)

    @contextmanager
    def _get_connection():
        yield mock_conn

    @contextmanager
    def _get_transaction():
        yield mock_conn

    mock_pool = MagicMock()
    mock_pool.get_connection = _get_connection
    mock_pool.get_transaction = _get_transaction

    with patch("app.infrastructure.db.dao.get_pool", return_value=mock_pool):
        yield {"pool": mock_pool, "conn": mock_conn, "cursor": mock_cursor}


# ── ReviewTaskDAO 测试 ──────────────────────────────────────


class TestReviewTaskDAO:
    def test_create_task(self, db):
        from app.infrastructure.db.dao import ReviewTaskDAO
        ReviewTaskDAO.create_task("T1", "D1", "technical")
        db["cursor"].execute.assert_called_once()
        db["conn"].commit.assert_called_once()

    def test_claim_pending_task_success(self, db):
        from app.infrastructure.db.dao import ReviewTaskDAO
        db["cursor"].fetchone.return_value = {
            "id": 1, "task_id": "T1", "document_id": "D1", "lib_type": "technical"
        }
        db["cursor"].rowcount = 1

        result = ReviewTaskDAO.claim_pending_task()

        assert result is not None
        assert result["task_id"] == "T1"

    def test_claim_pending_task_no_pending(self, db):
        from app.infrastructure.db.dao import ReviewTaskDAO
        db["cursor"].fetchone.return_value = None

        result = ReviewTaskDAO.claim_pending_task()

        assert result is None

    def test_claim_pending_task_race_condition(self, db):
        """UPDATE rowcount=0 表示被其他 worker 抢占"""
        from app.infrastructure.db.dao import ReviewTaskDAO
        db["cursor"].fetchone.return_value = {"id": 1, "task_id": "T1", "document_id": "D1", "lib_type": "tech"}
        db["cursor"].rowcount = 0

        result = ReviewTaskDAO.claim_pending_task()

        assert result is None

    def test_update_status_with_stats(self, db):
        from app.infrastructure.db.dao import ReviewTaskDAO
        ReviewTaskDAO.update_status("T1", "completed", stats_json={"total": 10})

        sql = db["cursor"].execute.call_args[0][0]
        assert "stats_json" in sql
        assert "status = %s" in sql

    def test_update_status_minimal(self, db):
        from app.infrastructure.db.dao import ReviewTaskDAO
        ReviewTaskDAO.update_status("T1", "failed", error_message="parse error")

        sql = db["cursor"].execute.call_args[0][0]
        assert "error_message" in sql

    def test_get_task_found(self, db):
        from app.infrastructure.db.dao import ReviewTaskDAO
        db["cursor"].fetchone.return_value = {"task_id": "T1", "status": "completed"}

        result = ReviewTaskDAO.get_task("T1")

        assert result["status"] == "completed"

    def test_get_task_not_found(self, db):
        from app.infrastructure.db.dao import ReviewTaskDAO
        db["cursor"].fetchone.return_value = None

        result = ReviewTaskDAO.get_task("T999")

        assert result is None


# ── DocumentDAO 测试 ────────────────────────────────────────


class TestDocumentDAO:
    def test_get_document_found(self, db):
        from app.infrastructure.db.dao import DocumentDAO
        db["cursor"].fetchone.return_value = {"document_id": "D1", "file_name": "test.docx"}

        result = DocumentDAO.get_document("D1")

        assert result["file_name"] == "test.docx"

    def test_get_document_not_found(self, db):
        from app.infrastructure.db.dao import DocumentDAO
        db["cursor"].fetchone.return_value = None

        assert DocumentDAO.get_document("D999") is None

    def test_create_document(self, db):
        from app.infrastructure.db.dao import DocumentDAO
        DocumentDAO.create_document("D1", "test.docx", "uploads/test.docx")

        db["cursor"].execute.assert_called_once()
        db["conn"].commit.assert_called_once()


# ── RuleDAO 测试 ────────────────────────────────────────────


class TestRuleDAO:
    def test_get_all_rules(self, db):
        from app.infrastructure.db.dao import RuleDAO
        db["cursor"].fetchall.return_value = [{"rule_id": "R1"}, {"rule_id": "R2"}]

        result = RuleDAO.get_all_rules("standard_rule")

        assert len(result) == 2

    def test_get_rule_count(self, db):
        from app.infrastructure.db.dao import RuleDAO
        db["cursor"].fetchone.return_value = {"cnt": 42}

        assert RuleDAO.get_rule_count("standard_rule") == 42

    def test_get_rule_by_rule_id(self, db):
        from app.infrastructure.db.dao import RuleDAO
        db["cursor"].fetchone.return_value = {"rule_id": "R1", "rule_content": "content"}

        result = RuleDAO.get_rule_by_rule_id("standard_rule", "R1")

        assert result["rule_id"] == "R1"

    def test_insert_rule_with_synonyms(self, db):
        from app.infrastructure.db.dao import RuleDAO
        db["cursor"].lastrowid = 100

        rule = {"rule_id": "R1", "rule_content": "c", "standard_opinion": "o",
                "rectification_guidance": "", "keywords": "k", "category": "",
                "synonyms": "syn"}

        result = RuleDAO.insert_rule("standard_rule", rule)

        assert result == 100
        sql = db["cursor"].execute.call_args[0][0]
        assert "synonyms" in sql

    def test_insert_rule_without_synonyms(self, db):
        from app.infrastructure.db.dao import RuleDAO
        db["cursor"].lastrowid = 101

        rule = {"rule_id": "R2", "rule_content": "c", "standard_opinion": "o",
                "rectification_guidance": "", "keywords": "k", "category": ""}

        RuleDAO.insert_rule("standard_rule", rule)

        sql = db["cursor"].execute.call_args[0][0]
        assert "synonyms" not in sql

    def test_update_rule_success(self, db):
        from app.infrastructure.db.dao import RuleDAO
        db["cursor"].rowcount = 1

        result = RuleDAO.update_rule("standard_rule", "R1", {"rule_content": "new content"})

        assert result is True

    def test_update_rule_no_valid_fields(self, db):
        from app.infrastructure.db.dao import RuleDAO
        result = RuleDAO.update_rule("standard_rule", "R1", {"invalid_field": "value"})

        assert result is False
        db["cursor"].execute.assert_not_called()

    def test_delete_rule_soft(self, db):
        from app.infrastructure.db.dao import RuleDAO
        db["cursor"].rowcount = 1

        result = RuleDAO.delete_rule("standard_rule", "R1")

        assert result is True
        sql = db["cursor"].execute.call_args[0][0]
        assert "is_active = 0" in sql

    def test_hard_delete_rule(self, db):
        from app.infrastructure.db.dao import RuleDAO
        db["cursor"].rowcount = 1

        result = RuleDAO.hard_delete_rule("standard_rule", "R1")

        assert result is True
        sql = db["cursor"].execute.call_args[0][0]
        assert "DELETE FROM" in sql


# ── ExternalRuleDAO 测试 ────────────────────────────────────


class TestExternalRuleDAO:
    def test_get_all_rules(self, db):
        from app.infrastructure.db.dao import ExternalRuleDAO

        with patch("app.infrastructure.db.pool.get_external_pool", return_value=db["pool"]):
            db["cursor"].fetchall.return_value = [{"rule_id": "ER1"}, {"rule_id": "ER2"}]

            result = ExternalRuleDAO.get_all_rules("ext_table")

            assert len(result) == 2
