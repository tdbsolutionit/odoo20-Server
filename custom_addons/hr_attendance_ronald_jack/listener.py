"""Optional dedicated process. This shell owns its cursor and commits each cycle."""

import time

from .terminal import wait_event


def run(env):
    cr = env.cr
    cr.execute("SELECT pg_try_advisory_lock(726451803)")
    if not cr.fetchone()[0]:
        raise SystemExit("A D2000 listener is already running.")
    cr.commit()
    try:
        companies = env["tdb.d2000.mapping"].search([]).company_id
        if len(companies) != 1:
            raise SystemExit("Sync a roster for one company first.")
        logs = env["tdb.d2000.log"].with_company(companies)
        jobs = logs.env["tdb.d2000.operation"]
        cr.commit()
        next_sync = 0
        while True:
            try:
                if time.monotonic() >= next_sync:
                    logs.action_sync()
                    cr.commit()
                    next_sync = time.monotonic() + 300
                    print("D2000: history reconciled", flush=True)
                changed = wait_event(logs.env, min(30, next_sync - time.monotonic()))
                cr.commit()
                jobs._heartbeat(live=True)
                cr.commit()
                if changed:
                    next_sync = 0
                time.sleep(0.25)
            except Exception:  # noqa: BLE001 - no raw device messages in logs
                cr.rollback()
                print("D2000: disconnected, retrying in 10 seconds", flush=True)
                time.sleep(10)
    finally:
        cr.rollback()
        cr.execute("SELECT pg_advisory_unlock(726451803)")
        cr.commit()
