"""The server's one door to Neo4j (spec §6.5, ADR-0038).

The only module that imports the driver, and the only one holding Cypher.
Every query runs in a read transaction, so Neo4j itself rejects a write.
Rows come back as plain dicts (`labels`/`props` for nodes); turning them
into answers is `traceability.py`'s job.
"""

from __future__ import annotations

from typing import Any

from neo4j import READ_ACCESS, Driver, GraphDatabase, ManagedTransaction

from .kg import kg_schema
from .settings import Settings

Row = dict[str, Any]

# Only these labels are ever spliced into Cypher.
_CITING_LABELS = frozenset({"ISSUE", "COMMIT"})

# How much of a SHA a Git commit's name starts with (ADR-0048).
_SHA_IN_NAME = 12


def _labels(variable: str) -> str:
    """A node's labels without the shared one, which is not a type. Pass
    `hidden` to the query."""
    return f"[l IN labels({variable}) WHERE l <> $hidden]"


class GraphReader:
    def __init__(self, driver: Driver, database: str | None = None) -> None:
        self._driver = driver
        self._database = database

    @classmethod
    def from_settings(cls, settings: Settings) -> GraphReader:
        auth = (settings.neo4j_user, settings.neo4j_password)
        return cls(GraphDatabase.driver(settings.neo4j_uri, auth=auth))

    def close(self) -> None:
        self._driver.close()

    def _read(self, cypher: str, **params: Any) -> list[Row]:
        def work(tx: ManagedTransaction) -> list[Row]:
            return [record.data() for record in tx.run(cypher, **params)]

        with self._driver.session(database=self._database, default_access_mode=READ_ACCESS) as session:
            return session.execute_read(work)

    def _node_pattern(self) -> str:
        """The label to match nodes by (ADR-0050), or none for a graph that
        ingestion hasn't (wholly) upgraded, or that holds other data too. Two
        counts Neo4j keeps, so no scan."""
        label = kg_schema().NODE_LABEL
        every = self._read("MATCH (n) RETURN count(n) AS c")[0]["c"]
        labelled = self._read(f"MATCH (n:{label}) RETURN count(n) AS c")[0]["c"]
        return f":{label}" if every == labelled else ""

    def ping(self) -> None:
        """Raises if Neo4j can't be reached."""
        self._driver.verify_connectivity()

    # A property only Git commits have is read from `properties(n)`: naming it
    # on the node makes Neo4j warn on a graph that has no Git commits.

    # ── lookup ──────────────────────────────────────────────────────────

    def find(self, query: str, types: list[str] | None, limit: int) -> list[Row]:
        return self._read(
            f"MATCH (n{self._node_pattern()}) "
            "WHERE ($types IS NULL OR any(l IN labels(n) WHERE l IN $types)) "
            "WITH n, toLower(coalesce(n.name, '')) AS name, toLower(coalesce(n.req_id, '')) AS req, "
            "     toLower(coalesce(n.path, '')) AS path, toString(n.work_item_id) AS wid, n.native_id AS nid "
            # A SHA's first 12 characters are in the commit's name; longer parts aren't.
            "WHERE name CONTAINS $q OR req CONTAINS $q OR path CONTAINS $q OR wid = $raw OR nid = $raw "
            "   OR (size($q) > $short AND n.vcs = 'git' AND nid CONTAINS $q) "
            f"RETURN {_labels('n')} AS labels, properties(n) AS props, "
            "       CASE WHEN name = $q OR req = $q OR path = $q OR wid = $raw OR nid = $raw "
            "            THEN 0 ELSE 1 END AS rank "
            "ORDER BY rank, name, n.id LIMIT $limit",
            q=query.lower(),
            raw=query,
            short=_SHA_IN_NAME,
            types=types,
            limit=limit,
            hidden=kg_schema().NODE_LABEL,
        )

    def node(self, node_id: str) -> Row | None:
        rows = self._read(
            f"MATCH (n{self._node_pattern()} {{id: $id}}) "
            f"RETURN {_labels('n')} AS labels, properties(n) AS props",
            id=node_id,
            hidden=kg_schema().NODE_LABEL,
        )
        return rows[0] if rows else None

    def edges(self, node_id: str) -> list[Row]:
        node = self._node_pattern()
        return self._read(
            f"MATCH (n{node} {{id: $id}})-[r]->(o) "
            "RETURN 'out' AS direction, type(r) AS type, properties(r) AS props, "
            f"       {_labels('o')} AS other_labels, properties(o) AS other "
            "UNION ALL "
            f"MATCH (n{node} {{id: $id}})<-[r]-(o) "
            "RETURN 'in' AS direction, type(r) AS type, properties(r) AS props, "
            f"       {_labels('o')} AS other_labels, properties(o) AS other",
            id=node_id,
            hidden=kg_schema().NODE_LABEL,
        )

    # ── requirements ────────────────────────────────────────────────────

    def requirements(self, req_ids: list[str]) -> list[Row]:
        return self._read(
            "MATCH (r:REQUIREMENT) WHERE r.req_id IN $ids RETURN properties(r) AS props ORDER BY r.source_file, r.id",
            ids=req_ids,
        )

    def requirement_ids(self) -> list[str]:
        rows = self._read("MATCH (r:REQUIREMENT) RETURN DISTINCT r.req_id AS req_id")
        return [row["req_id"] for row in rows if row["req_id"]]

    def citing(self, label: str, req_id: str) -> list[Row]:
        """ISSUE or COMMIT nodes that cite `req_id`: in their own text
        (`requirement_ids`) or, for a Git commit, in a merged branch's name."""
        if label not in _CITING_LABELS:
            raise ValueError(label)
        return self._read(
            f"MATCH (n:{label}) WITH n, properties(n) AS p "
            "WHERE $rid IN coalesce(p.requirement_ids, []) OR $rid IN coalesce(p.branch_requirement_ids, []) "
            "RETURN properties(n) AS props",
            rid=req_id,
        )

    # ── issues and commits ──────────────────────────────────────────────

    def issues(self, work_item_id: int, project_url: str | None) -> list[Row]:
        return self._read(
            "MATCH (i:ISSUE {work_item_id: $wid}) "
            "WHERE $project IS NULL OR i.project_url = $project "
            "RETURN properties(i) AS props ORDER BY i.project_url",
            wid=work_item_id,
            project=project_url,
        )

    def azure_work_items(self, work_item_ids: list[int]) -> list[Row]:
        """Azure DevOps work items with these ids, in any project."""
        return self._read(
            "MATCH (i:ISSUE) WHERE i.tracker = 'azure-devops' AND i.work_item_id IN $ids "
            "RETURN properties(i) AS props",
            ids=work_item_ids,
        )

    def commits_citing_keys(self, keys: list[str]) -> list[Row]:
        """Commits with one of these issue keys, from the message or a branch name."""
        return self._read(
            "MATCH (c:COMMIT) WITH c, properties(c) AS p "
            "WHERE any(k IN coalesce(p.issue_keys, []) WHERE k IN $keys) "
            "   OR any(k IN coalesce(p.branch_issue_keys, []) WHERE k IN $keys) "
            "RETURN properties(c) AS props",
            keys=keys,
        )

    # "Same project" is null-safe: an issue written without a project_url
    # still finds the parent and related items written without one.

    def issues_in_project(self, project_url: str | None, work_item_ids: list[object]) -> list[Row]:
        return self._read(
            "MATCH (i:ISSUE) WHERE coalesce(i.project_url, '') = coalesce($project, '') AND i.work_item_id IN $ids RETURN properties(i) AS props",
            project=project_url,
            ids=work_item_ids,
        )

    def children(self, project_url: str | None, work_item_id: int) -> list[Row]:
        return self._read(
            "MATCH (i:ISSUE) WHERE coalesce(i.project_url, '') = coalesce($project, '') AND i.parent_id = $wid RETURN properties(i) AS props",
            project=project_url,
            wid=work_item_id,
        )

    def related_to(self, project_url: str | None, work_item_id: int) -> list[Row]:
        """Issues whose own `related_ids` name this work item."""
        return self._read(
            "MATCH (i:ISSUE) WHERE coalesce(i.project_url, '') = coalesce($project, '') AND $wid IN coalesce(i.related_ids, []) "
            "RETURN properties(i) AS props",
            project=project_url,
            wid=work_item_id,
        )

    def issues_attaching(self, md5s: list[str], names: list[str]) -> list[Row]:
        return self._read(
            "MATCH (i:ISSUE) "
            "WHERE any(m IN coalesce(i.attachment_md5s, []) WHERE m IN $md5s) "
            "   OR any(n IN coalesce(i.attachment_names, []) WHERE n IN $names) "
            "RETURN properties(i) AS props",
            md5s=md5s,
            names=names,
        )

    def commits_referencing(self, issue_ids: list[str]) -> list[Row]:
        return self._read(
            "MATCH (c:COMMIT)-[r:REFERENCES]->(i:ISSUE) WHERE i.id IN $ids "
            "RETURN i.id AS issue_id, properties(c) AS commit, r.via AS via",
            ids=issue_ids,
        )

    def issues_referenced_by(self, commit_ids: list[str]) -> list[Row]:
        return self._read(
            "MATCH (c:COMMIT)-[r:REFERENCES]->(i:ISSUE) WHERE c.id IN $ids "
            "RETURN c.id AS commit_id, properties(i) AS issue, r.via AS via",
            ids=commit_ids,
        )

    # ── files ───────────────────────────────────────────────────────────

    def files(self, path: str, code_root: str | None, *, suffix: bool) -> list[Row]:
        """SOURCE_FILE nodes by lower-cased repo-relative path: equal to
        `path`, or ending in `/path` when `suffix` is set."""
        condition = "toLower(f.path) ENDS WITH $p" if suffix else "toLower(f.path) = $p"
        return self._read(
            f"MATCH (f:SOURCE_FILE) WHERE {condition} AND ($root IS NULL OR f.code_root = $root) "
            "RETURN properties(f) AS props ORDER BY f.code_root, f.path",
            p=f"/{path}" if suffix else path,
            root=code_root,
        )

    def changes_from(self, node_ids: list[str]) -> list[Row]:
        return self._read(
            "MATCH (x)-[r:CHANGES]->(f:SOURCE_FILE) WHERE x.id IN $ids "
            "RETURN x.id AS from_id, properties(f) AS file, r.via AS via, r.change AS change",
            ids=node_ids,
        )

    def changers_of(self, file_id: str) -> list[Row]:
        return self._read(
            f"MATCH (x)-[r:CHANGES]->(f:SOURCE_FILE{self._node_pattern()} {{id: $id}}) "
            f"RETURN {_labels('x')} AS labels, properties(x) AS props, r.via AS via, r.change AS change",
            id=file_id,
            hidden=kg_schema().NODE_LABEL,
        )

    # ── documents ───────────────────────────────────────────────────────

    def documents(self, md5s: list[str], names: list[str]) -> list[Row]:
        """Ingested documents (nodes carrying `source_file`, i.e. docx-derived)
        whose content hash or file name is in the given lists."""
        return self._read(
            "MATCH (d) WHERE d.source_file IS NOT NULL AND d.source_doc IS NOT NULL "
            "  AND (d.content_hash IN $md5s OR d.source_file IN $names) "
            "RETURN DISTINCT d.source_doc AS source_doc, d.source_file AS source_file, "
            "       d.content_hash AS content_hash "
            "ORDER BY source_file, source_doc",
            md5s=md5s,
            names=names,
        )

    # ── overview ────────────────────────────────────────────────────────

    def label_counts(self) -> list[Row]:
        return self._read(
            "MATCH (n) UNWIND labels(n) AS label WITH label WHERE label <> $hidden "
            "RETURN label, count(*) AS count ORDER BY label",
            hidden=kg_schema().NODE_LABEL,
        )

    def schema_versions(self) -> list[str]:
        rows = self._read(
            "MATCH (n) WHERE n.schema_version IS NOT NULL "
            "RETURN DISTINCT n.schema_version AS v ORDER BY v"
        )
        return [row["v"] for row in rows]

    def project_counts(self) -> list[Row]:
        return self._read(
            "MATCH (n) WHERE (n:ISSUE OR n:COMMIT) AND n.project_url IS NOT NULL "
            "RETURN n.project_url AS project_url, "
            "       sum(CASE WHEN n:ISSUE THEN 1 ELSE 0 END) AS issues, "
            "       sum(CASE WHEN n:COMMIT THEN 1 ELSE 0 END) AS commits "
            "ORDER BY project_url"
        )

    def repository_counts(self) -> list[Row]:
        """Commits per repository. Only Git commits carry `repository`."""
        return self._read(
            "MATCH (c:COMMIT) WITH properties(c) AS p WHERE p.repository IS NOT NULL "
            "RETURN p.repository AS name, p.vcs AS vcs, count(*) AS commits "
            "ORDER BY name, vcs"
        )

    def code_root_counts(self) -> list[Row]:
        return self._read(
            "MATCH (f:SOURCE_FILE) WHERE f.code_root IS NOT NULL "
            "RETURN f.code_root AS code_root, count(*) AS files ORDER BY code_root"
        )
