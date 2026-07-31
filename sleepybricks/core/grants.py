"""Pure helpers for building Unity Catalog ``GRANT`` statements.

The ``grant`` command turns a principal + access level + Unity Catalog object
into a series of ``GRANT`` statements. The statement-building here is kept free
of any SDK/network calls so it can be unit-tested in isolation; the command
layer is responsible for enumerating schemas/tables and executing the results.
"""

from __future__ import annotations

from dataclasses import dataclass

# Table-level privileges granted for each access level. ``USE_CATALOG`` and
# ``USE_SCHEMA`` are always issued as prerequisites regardless of level, so this
# table only covers the object-level grant.
ACCESS_TABLE_PRIVILEGES: dict[str, str] = {
    "read": "SELECT",
    "write": "SELECT, MODIFY",
    "all": "ALL PRIVILEGES",
    "manage": "MANAGE",
}


@dataclass(frozen=True)
class UnityObject:
    """A parsed, fully-qualified Unity Catalog object.

    Attributes:
        catalog: The catalog name (always present).
        schema: The schema name, or ``None`` for a catalog-level object.
        table: The table name, or ``None`` for a catalog- or schema-level object.
    """

    catalog: str
    schema: str | None
    table: str | None

    @property
    def level(self) -> str:
        """Return the object's granularity: ``table``, ``schema``, or ``catalog``."""

        if self.table is not None:
            return "table"
        if self.schema is not None:
            return "schema"
        return "catalog"


def parseUnityObject(object_name: str) -> UnityObject:
    """Parse a dotted Unity Catalog name into its components.

    Args:
        object_name: A ``catalog``, ``catalog.schema``, or
            ``catalog.schema.table`` identifier.

    Returns:
        The parsed :class:`UnityObject`.

    Raises:
        ValueError: If the name is empty, has more than three parts, or any part
            is blank.
    """

    parts = object_name.split(".")
    if not 1 <= len(parts) <= 3 or any(not part.strip() for part in parts):
        raise ValueError(
            f"Invalid object '{object_name}'. Use one of: catalog, catalog.schema, "
            "or catalog.schema.table."
        )

    stripped = [part.strip() for part in parts]
    return UnityObject(
        catalog=stripped[0],
        schema=stripped[1] if len(stripped) >= 2 else None,
        table=stripped[2] if len(stripped) == 3 else None,
    )


def quotePrincipal(principal: str) -> str:
    """Backtick-quote a principal for safe use in a ``GRANT ... TO`` clause.

    Args:
        principal: The user email, group name, or service-principal application
            id to grant to.

    Returns:
        The principal wrapped in backticks, with any embedded backticks escaped.
    """

    escaped = principal.replace("`", "``")
    return f"`{escaped}`"


def buildGrantStatements(
    catalog: str,
    schema_tables: dict[str, list[str]],
    principal: str,
    access: str,
) -> list[str]:
    """Build the ordered ``GRANT`` statements for a resolved object scope.

    Always issues ``USE_CATALOG`` once, then ``USE_SCHEMA`` per schema, then the
    access-appropriate privilege per table — matching the semantics that reading
    a table requires traversal grants on its parents.

    Args:
        catalog: The catalog name.
        schema_tables: Mapping of schema name to the table names in scope. A
            table-level grant passes ``{schema: [table]}``; a schema-level grant
            passes every table in the schema; a catalog-level grant passes every
            schema and its tables.
        principal: The user/group/service-principal to grant to.
        access: One of ``read``, ``write``, ``all``, ``manage``.

    Returns:
        The ``GRANT`` statements in execution order.

    Raises:
        KeyError: If ``access`` is not a known level.
    """

    table_privileges = ACCESS_TABLE_PRIVILEGES[access]
    who = quotePrincipal(principal)

    statements = [f"GRANT USE_CATALOG ON CATALOG {catalog} TO {who};"]
    for schema, tables in schema_tables.items():
        statements.append(f"GRANT USE_SCHEMA ON SCHEMA {catalog}.{schema} TO {who};")
        for table in tables:
            statements.append(
                f"GRANT {table_privileges} ON TABLE {catalog}.{schema}.{table} TO {who};"
            )
    return statements
