import re
from contextlib import contextmanager

import pytest

from mlverify.core.errors import IntegrityError
from mlverify.core.legacy import PG_SCHEMA_RENAMED
from mlverify.provenance import postgres_schema
from mlverify.provenance.postgres_schema import (
    POSTGRES_DDL,
    POSTGRES_SCHEMA_VERSION,
    SCHEMA_NAME,
    install_schema,
    validate_schema,
)

LOCK = "SELECT pg_advisory_xact_lock(%s)"
EXISTS = "SELECT to_regnamespace(%s)"
VERSION = "SELECT obj_description(to_regnamespace(%s), 'pg_namespace')"
# Once SCHEMA_NAME has an old name (after the rename), install and a failed marker check also
# ask whether the old schema is there: one more EXISTS probe. Before the rename there is none.
OLD_SCHEMA = PG_SCHEMA_RENAMED.get(SCHEMA_NAME)
OLD_PROBE = [] if OLD_SCHEMA is None else [EXISTS]

EXPECTED_TABLES = (
    "generations",
    "active_generation",
    "metadata",
    "entities",
    "provenance_edges",
    "dataset_edges",
    "sample_changes",
    "dataset_edge_changes",
    "entity_status",
    "ingest_checkpoints",
    "ingested_artifacts",
    "maintenance_decisions",
)


class _Result:
    def __init__(self, row):
        self._row = row

    def fetchone(self):
        return self._row


class _Connection:
    def __init__(self, *, exists=False, version=None):
        self.statements = []
        self.exists = exists
        self.version = version
        self.transactions = 0

    @contextmanager
    def transaction(self):
        self.transactions += 1
        yield

    def execute(self, statement, params=None):
        self.statements.append((statement, params))
        if "to_regnamespace" in statement and "obj_description" not in statement:
            # with ``exists`` the database holds the current schema, never an old one
            ours = self.exists and params[0] == postgres_schema.SCHEMA_NAME
            return _Result((params[0],) if ours else (None,))
        if "obj_description" in statement:
            return _Result(self.version)
        return _Result(None)


def test_schema_declares_every_normalized_table_and_no_trigger():
    sql = "\n".join(POSTGRES_DDL)
    for table in EXPECTED_TABLES:
        assert f"CREATE TABLE IF NOT EXISTS mlverify_provenance.{table}" in sql
    assert "JSONB" in sql
    assert "change_ids_json" not in sql
    assert "CREATE TRIGGER" not in sql
    assert "DEFERRABLE INITIALLY DEFERRED" in sql


def test_schema_has_forward_reverse_status_and_artifact_indexes():
    sql = "\n".join(POSTGRES_DDL)
    for name in ("edges_source", "edges_target", "status_head_state", "changes_sample"):
        assert f"CREATE INDEX IF NOT EXISTS {name}" in sql
    assert "dataset_edges_target" in sql
    assert "status_entity_head" in sql
    assert "dataset_edge_changes_change" in sql
    assert "status_predecessor" in sql
    assert "WHERE predecessor_id IS NOT NULL" in sql


def test_schema_declares_every_vocabulary_member():
    sql = "\n".join(POSTGRES_DDL)
    for value in (
        "DERIVED_FROM",
        "CONTAINS_CHANGE",
        "USES_SPLIT",
        "CONSUMED_BY",
        "PRODUCED_BY",
        "EVALUATED_BY",
        "COMBINED_INTO",
        "SUPERSEDES",
        "BACKED_UP_AS",
        "SUBMITTED_AS",
        "ADDED",
        "REMOVED",
        "MODIFIED",
        "VIEWS",
        "LABELS",
        "LABEL_SOURCE",
        "GROUP",
        "META",
        "UNKNOWN",
        "INPUT_AFFECTING",
        "TRAINING_AFFECTING",
        "SPLIT_AFFECTING",
        "EVALUATION_AFFECTING",
        "DISPLAY_ONLY",
        "VALID",
        "STALE",
        "REVIEW",
        "BROKEN",
        "incremental",
        "full",
        "auto",
        "NO_OP",
        "INCREMENTAL",
        "FULL",
        "verified_zero_semantic_changes",
        "requested_incremental",
        "requested_full",
        "calibrated_incremental_lower_confident_cost",
        "calibrated_full_lower_or_uncertain_cost",
        "fallback_policy_absent_full",
        "duplicate_artifact_no_op",
    ):
        assert value in sql


def test_schema_declares_every_hash_and_numeric_constraint():
    sql = "\n".join(POSTGRES_DDL)
    for column in (
        "graph_hash",
        "graph_record_sum",
        "canonical_snapshot_hash",
        "change_id",
        "from_samples_hash",
        "to_samples_hash",
        "before_row_hash",
        "after_row_hash",
        "prefix_sha256",
        "last_event_id",
        "manifest_sha256",
    ):
        assert f"{column} char(64)" in sql
        assert f"CHECK ({column} ~ '^[0-9a-f]{{64}}$')" in sql
    for constraint in (
        "graph_record_count >= 0",
        "consumed_bytes >= 0",
        "changed_samples >= 0",
        "dirty_entities >= 0",
        "total_entities >= 0",
        "total_edges >= 0",
        "historical_changes >= 0",
        "head_count >= 0",
        "estimated_incremental_ms IS NULL OR estimated_incremental_ms >= 0",
        "estimated_full_ms IS NULL OR estimated_full_ms >= 0",
        "elapsed_ms >= 0",
        "dirty_ratio >= 0 AND dirty_ratio <= 1",
    ):
        assert constraint in sql


def test_schema_declares_generation_and_normalized_join_foreign_keys():
    sql = "\n".join(POSTGRES_DDL)
    assert "singleton IS TRUE" in sql
    assert "REFERENCES mlverify_provenance.generations(generation_id) ON DELETE CASCADE" in sql
    assert (
        "REFERENCES mlverify_provenance.dataset_edges(generation_id, source_id, target_id)" in sql
    )
    assert "REFERENCES mlverify_provenance.sample_changes(generation_id, change_id)" in sql


def test_every_foreign_key_has_a_leading_supporting_index():
    """Inventory all inline/composite FKs, including PK and UNIQUE backing indexes."""
    tables = {}
    for statement in POSTGRES_DDL:
        table = re.match(r"CREATE TABLE IF NOT EXISTS mlverify_provenance\.(\w+) \(", statement)
        if table:
            tables[table[1]] = statement
    missing = []
    foreign_key_count = 0

    def split(value):
        return tuple(part.strip() for part in value.split(","))

    for table, ddl in tables.items():
        foreign_keys = [split(value) for value in re.findall(r"FOREIGN KEY \(([^)]+)\)", ddl)]
        foreign_keys += [
            (column,)
            for column in re.findall(r"^\s*(\w+) [^,\n]+\s+REFERENCES ", ddl, re.MULTILINE)
        ]
        indexes = [split(value) for value in re.findall(r"PRIMARY KEY \(([^)]+)\)", ddl)]
        indexes += [
            (column,)
            for column in re.findall(r"^\s*(\w+) \w+ (?:PRIMARY KEY|UNIQUE)", ddl, re.MULTILINE)
        ]
        for statement in POSTGRES_DDL:
            found = re.search(rf"ON mlverify_provenance\.{table}\(([^)]+)\)", statement)
            if found:
                indexes.append(split(found[1]))
        foreign_key_count += len(foreign_keys)
        for columns in foreign_keys:
            if not any(index[: len(columns)] == columns for index in indexes):
                missing.append((table, columns))
    assert foreign_key_count == 22
    assert missing == []


def test_install_locks_before_any_catalog_read_or_ddl():
    connection = _Connection()
    install_schema(connection)
    lock = (postgres_schema.WRITER_LOCK_KEY,)
    assert connection.statements[0] == ("SELECT pg_advisory_xact_lock(%s)", lock)


def test_install_creates_and_marks_a_new_schema_in_one_transaction():
    connection = _Connection()

    install_schema(connection)

    assert connection.transactions == 1
    statements = [statement for statement, _params in connection.statements]
    assert statements == [LOCK, *OLD_PROBE, EXISTS, *POSTGRES_DDL]
    assert statements[-1].startswith("COMMENT ON SCHEMA")
    assert POSTGRES_SCHEMA_VERSION == 1
    assert SCHEMA_NAME == "mlverify_provenance"


@pytest.mark.parametrize("version", [None, ("mlverify_provenance_schema_version=2",)])
def test_install_rejects_existing_schema_without_matching_marker(version):
    connection = _Connection(exists=True, version=version)

    with pytest.raises(IntegrityError, match="mismatch: PostgreSQL provenance schema version"):
        install_schema(connection)

    assert [statement for statement, _params in connection.statements] == [
        LOCK,
        *OLD_PROBE,
        EXISTS,
        VERSION,
        *OLD_PROBE,
    ]


def test_install_is_idempotent_for_existing_matching_schema():
    connection = _Connection(exists=True, version=("mlverify_provenance_schema_version=1",))

    install_schema(connection)

    statements = [statement for statement, _params in connection.statements]
    assert statements == [LOCK, *OLD_PROBE, EXISTS, VERSION, *POSTGRES_DDL[1:-1]]


@pytest.mark.parametrize("value", [None, ("wrong",)])
def test_validate_schema_rejects_absent_or_wrong_version(value):
    with pytest.raises(IntegrityError, match="mismatch: PostgreSQL provenance schema version"):
        validate_schema(_Connection(version=value))


def test_validate_schema_accepts_installed_version_marker():
    connection = _Connection(version=("mlverify_provenance_schema_version=1",))

    validate_schema(connection)

    assert connection.transactions == 1
    assert connection.statements[0][1] == (SCHEMA_NAME,)


def test_validate_schema_is_absence_safe_and_uses_to_regnamespace():
    connection = _Connection()

    with pytest.raises(IntegrityError, match="mismatch: PostgreSQL provenance schema version"):
        validate_schema(connection)

    assert connection.statements == [
        (VERSION, (SCHEMA_NAME,)),
        *[(probe, (OLD_SCHEMA,)) for probe in OLD_PROBE],
    ]


class _Catalog(_Connection):
    """A fake whose ``to_regnamespace`` answers by the name asked about."""

    def __init__(self, *, schemas=(), version=None):
        super().__init__(version=version)
        self.schemas = set(schemas)

    def execute(self, statement, params=None):
        if "to_regnamespace" in statement and "obj_description" not in statement:
            self.statements.append((statement, params))
            return _Result((params[0] if params[0] in self.schemas else None,))
        return super().execute(statement, params)


# The new schema name is spelled out (the rename leaves it as it is); the old one is the table's.
NEW_SCHEMA = "mlverify_provenance"
RENAMED_FROM = PG_SCHEMA_RENAMED[NEW_SCHEMA]


def _after_the_rename(monkeypatch):
    """SCHEMA_NAME as the rename makes it (after the rename it already is)."""
    monkeypatch.setattr(postgres_schema, "SCHEMA_NAME", NEW_SCHEMA)


def _before_the_rename(monkeypatch):
    """SCHEMA_NAME as it was before the rename (before the rename it still is)."""
    monkeypatch.setattr(postgres_schema, "SCHEMA_NAME", RENAMED_FROM)


def test_install_refuses_a_database_with_the_old_schema(monkeypatch):
    _after_the_rename(monkeypatch)
    connection = _Catalog(schemas={RENAMED_FROM})

    with pytest.raises(IntegrityError, match=rf"^mismatch: .*{RENAMED_FROM}") as caught:
        install_schema(connection)

    assert "clean database" in str(caught.value) and "rebuild" in str(caught.value)
    assert not any("CREATE" in statement for statement, _p in connection.statements)


def test_install_without_the_old_schema_proceeds(monkeypatch):
    _after_the_rename(monkeypatch)
    connection = _Catalog()

    install_schema(connection)

    asked = [params for statement, params in connection.statements if statement == EXISTS]
    assert asked == [(RENAMED_FROM,), (NEW_SCHEMA,)]
    assert any(statement.startswith("CREATE SCHEMA") for statement, _p in connection.statements)


def test_install_before_the_rename_does_not_look_for_an_old_schema(monkeypatch):
    _before_the_rename(monkeypatch)
    connection = _Catalog()

    install_schema(connection)

    asked = [
        params for statement, params in connection.statements if "to_regnamespace" in statement
    ]
    assert asked == [(RENAMED_FROM,)]


def test_validate_points_at_a_rebuild_when_only_the_old_schema_exists(monkeypatch):
    _after_the_rename(monkeypatch)
    connection = _Catalog(schemas={RENAMED_FROM})

    with pytest.raises(IntegrityError, match=rf"^mismatch: .*{RENAMED_FROM}"):
        validate_schema(connection)


def test_validate_with_neither_schema_keeps_the_plain_mismatch(monkeypatch):
    _after_the_rename(monkeypatch)

    with pytest.raises(IntegrityError, match="^mismatch: PostgreSQL provenance schema version$"):
        validate_schema(_Catalog())
