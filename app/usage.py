# usage.py
#
# The daily limit of generated questions (docs/v2-design.md).
#
#   reserved = questions held by jobs still running
#   consumed = questions delivered by finished jobs
#
# Both live in one row per user and day (the day in Europe/Madrid). A test
# reserves its questions when it is created and the job settles the
# reservation exactly once when it ends.

from datetime import date
from uuid import UUID

from sqlalchemy import text


def reserve(
    connection, user_id: UUID, day: date, count: int, limit: int
) -> bool:
    """Hold `count` questions of today's limit. False if they do not fit.

    The check and the increment are ONE conditional UPDATE: it locks the row,
    so two simultaneous requests cannot both pass with the same old totals.
    """
    connection.execute(
        text(
            """
            INSERT INTO public.daily_usage (user_id, day, reserved, consumed)
            VALUES (:user_id, :day, 0, 0)
            ON CONFLICT (user_id, day) DO NOTHING
            """
        ),
        {"user_id": user_id, "day": day},
    )
    updated = connection.execute(
        text(
            """
            UPDATE public.daily_usage
            SET reserved = reserved + :count
            WHERE user_id = :user_id AND day = :day
              AND reserved + consumed + :count <= :limit
            """
        ),
        {"user_id": user_id, "day": day, "count": count, "limit": limit},
    ).rowcount

    return updated == 1


def remaining(connection, user_id: UUID, day: date, limit: int) -> int:
    used = connection.execute(
        text(
            """
            SELECT reserved + consumed FROM public.daily_usage
            WHERE user_id = :user_id AND day = :day
            """
        ),
        {"user_id": user_id, "day": day},
    ).scalar_one_or_none()

    return max(0, limit - (used or 0))


def close_reservation(connection, job_id: int) -> None:
    """Settle a job's reservation, in the caller's transaction.

    The job's accepted_count (questions actually saved) moves to `consumed`
    and the whole reservation is returned. The `reservation_status = 'held'`
    condition makes a second call do nothing. It always uses the day of the
    reservation, even if the job ends after midnight.
    """
    row = connection.execute(
        text(
            """
            UPDATE public.jobs
            SET reservation_status = CASE WHEN accepted_count > 0
                                          THEN 'finalized'
                                          ELSE 'released' END
            WHERE id = :job_id AND reservation_status = 'held'
            RETURNING user_id, reservation_day, reserved_count, accepted_count
            """
        ),
        {"job_id": job_id},
    ).one_or_none()

    if row is None:
        return

    connection.execute(
        text(
            """
            UPDATE public.daily_usage
            SET reserved = reserved - :reserved,
                consumed = consumed + :accepted
            WHERE user_id = :user_id AND day = :day
            """
        ),
        {
            "reserved": row.reserved_count,
            "accepted": row.accepted_count,
            "user_id": row.user_id,
            "day": row.reservation_day,
        },
    )
