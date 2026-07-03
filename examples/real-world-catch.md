# Real-world catch: `kennethreitz/records`

On its first hunt across popular open-source repos (2026-07-04), Doc-Drift Sentinel
audited [`kennethreitz/records`](https://github.com/kennethreitz/records) (~7k ⭐) and
found genuine documentation drift that had gone unnoticed.

## What the README claims

> Transactions: `t = Database.transaction(); t.commit()`.

## What the code actually does (`records.py`)

```python
@contextmanager
def transaction(self):
    """A context manager for executing a transaction on this Database."""
    conn = self.get_connection()
    tx = conn.transaction()
    try:
        yield conn
        tx.commit()
    except:
        tx.rollback()
    finally:
        conn.close()
```

`Database.transaction()` is a **context manager** that yields a connection and
commits internally. A user who follows the README literally gets:

```python
t = db.transaction()   # a _GeneratorContextManager, not a transaction
t.commit()             # AttributeError: no attribute 'commit'
```

The documented example cannot run.

## The agent's verdict and fix (verbatim)

> **drifted** — records.py lines 335–343 show `transaction()` is decorated with
> `@contextmanager` and yields a connection (`conn`), with commit/rollback handled
> internally; it does not return a transaction object with a `.commit()` method as
> documented.

```diff
--- a/README.md
+++ b/README.md
@@ -72,7 +72,7 @@
 -   Safe parameterization:
     `Database.query('life=:everything', everything=42)`.
 -   Queries can be passed as strings or filenames, parameters supported.
--   Transactions: `t = Database.transaction(); t.commit()`.
+-   Transactions: `with Database.transaction() as conn: ...`.
 -   Bulk actions: `Database.bulk_query()` &
     `Database.bulk_query_file()`.
```

The fix passed the agent's self-verification and was confirmed by human review of
the source before publication.

## Scorecard from the same hunt

| Repository | Claims checked | Verdicts | Hand-verified |
|---|---|---|---|
| `theskumar/python-dotenv` | 18 | 16 ok, 2 unverifiable, 0 drifted | ✅ |
| `sivel/speedtest-cli` | 25 | 25 ok | — |
| `nvbn/thefuck` | 30 | 30 ok | — |
| `kennethreitz/records` | 30 | 29 ok, **1 drifted (genuine)** | ✅ |

One drift claimed across ~100 real-world checks — and it was real. The agent is
tuned to accuse rarely and be right when it does.
