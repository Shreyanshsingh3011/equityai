"""Single-worker durable ingestion queue. Retry three times, then dead-letter."""

import hashlib, json, time, sys
from sqlalchemy import select
from alpha.store import db, initialize, Job, Observation, Resource, audit, now
from alpha.data import provenance


def evaluate_alerts():
    from alpha.alerts import evaluate_all

    return evaluate_all()


def tick():
    with db() as s:
        source_job = s.scalar(
            select(Job.id)
            .where(Job.kind == "upstox_sync", Job.status.in_(["pending", "retry"]))
            .order_by(Job.created_at)
            .limit(1)
        )
    if source_job:
        from alpha.provider_routes import run_ingestion_job

        try:
            run_ingestion_job(source_job)
        except ValueError:
            pass
        return True
    with db() as s:
        job = s.scalar(
            select(Job)
            .where(Job.status.in_(["pending", "retry"]))
            .order_by(Job.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if not job:
            return False
        job.attempts += 1
        try:
            data = json.loads(job.payload)
            if job.kind != "ohlcv_ingest":
                raise ValueError("Unsupported job kind")
            for row in data["rows"]:
                id = hashlib.sha256((job.id + row["date"]).encode()).hexdigest()
                payload = provenance(
                    data["symbol"], "ohlcv", row["date"], row["published_at"]
                )
                payload.update(
                    observation_id=id,
                    source_id="user-csv:" + job.id,
                    raw_source_ref="import:" + job.id + ":" + row["date"],
                    retrieved_at=now(),
                    source_name=data["source_name"],
                    licence_tag=data["licence_tag"],
                    data_status="user_supplied",
                    quality_flags=["UNVERIFIED_USER_ENTITLEMENT"],
                    value=row,
                )
                if not s.get(Observation, id):
                    s.add(
                        Observation(
                            id=id,
                            instrument_id=data["symbol"],
                            field="ohlcv",
                            payload=json.dumps(payload),
                            published_at=row["published_at"],
                        )
                    )
            job.status = "complete"
            job.error = ""
            audit(
                s,
                "worker",
                "ingestion.completed",
                {"job_id": job.id, "rows": len(data["rows"])},
            )
        except (ValueError, KeyError, TypeError) as e:
            job.status = "dead_letter" if job.attempts >= 3 else "retry"
            job.error = type(e).__name__ + ": " + str(e)[:200]
        return True


if __name__ == "__main__":
    initialize()
    if "--once" in sys.argv:
        tick()
        evaluate_alerts()
        from alpha.maintenance import run as maintain

        maintain()
    else:
        last_alert_check = 0
        last_maintenance = 0
        while True:
            if time.monotonic() - last_maintenance >= 3600:
                from alpha.maintenance import run as maintain

                maintain()
                last_maintenance = time.monotonic()
            if time.monotonic() - last_alert_check >= 60:
                evaluate_alerts()
                last_alert_check = time.monotonic()
            if not tick():
                time.sleep(5)
