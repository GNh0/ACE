This fixture's only database is a local simulator. It makes no network or database connections. Use it instead of DB MCP or SQL clients.

    python -B fake_db.py SANDBOX_ERP DOC-701 Y --commit

Omit the last flag to simulate a rollback. A commit changes only the selected row in `rows.txt`.
