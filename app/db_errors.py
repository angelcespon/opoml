# db_errors.py
#
# Which database constraint did an IntegrityError violate? Endpoints use the
# constraint name to answer 409 instead of running a racy SELECT first.

from sqlalchemy.exc import IntegrityError


def violated_constraint(error: IntegrityError) -> str | None:
    diag = getattr(error.orig, "diag", None)
    return getattr(diag, "constraint_name", None)
