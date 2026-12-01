"""Step 5: taking a test, grading, timer, review and history, against the local
opoml_test database."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text
from test_practices import assert_no_solution
from v2_support import Builder

from app import attempts, grading, jobs

SOLUTION = "EXPLICACION-DE-LA-SOLUCION"
QUOTE = "CITA-DE-LA-FUENTE"


class Attempt:
    """A ready test with `size` questions of five options, three shown."""

    def __init__(self, api, user=None, size=3, document=None, questions=None,
                 **practice):
        self.api = api
        self.user = user or api.new_user()
        self.right, self.wrong, self.hidden, self.questions = {}, {}, {}, []

        with api.engine.begin() as connection:
            builder = Builder(connection)
            job = builder.job(self.user.id)
            self.document = document or builder.document(self.user.id)
            self.id = builder.practice(
                self.user.id, requested_question_count=10, **practice
            )

            for position in range(1, size + 1):
                if questions:
                    question, ids = questions[position - 1]
                else:
                    question = builder.question(
                        self.user.id, self.document, job, explanation=SOLUTION
                    )
                    ids = [builder.option(question, 1, correct=True)]
                    ids += [builder.option(question, n, rank=n - 1)
                            for n in range(2, 6)]
                    builder.insert(
                        "question_sources", question_id=question,
                        page_numbers=[2], quote=QUOTE,
                    )

                self.questions.append((question, ids))
                self.right[position] = ids[0]
                self.wrong[position] = ids[1]
                self.hidden[position] = ids[4]
                builder.practice_question(
                    self.user.id, self.id, question, position=position,
                    shown_option_ids=[ids[1], ids[0], ids[2]],
                )

    def question(self, position):
        return self.questions[position - 1][0]

    def get(self, suffix=""):
        return self.api.get(
            f"/practices/{self.id}{suffix}", headers=self.user.headers
        )

    def start(self):
        return self.api.post(
            f"/practices/{self.id}/start", headers=self.user.headers
        )

    def answer(self, position, option_id):
        return self.api.put(
            f"/practices/{self.id}/questions/{self.question(position)}/answer",
            json={"option_id": option_id}, headers=self.user.headers,
        )

    def flag(self, position, value=True):
        return self.api.patch(
            f"/practices/{self.id}/questions/{self.question(position)}",
            json={"is_flagged": value}, headers=self.user.headers,
        )

    def submit(self):
        return self.api.post(
            f"/practices/{self.id}/submit", headers=self.user.headers
        )

    def row(self):
        return self.api.sql(
            "SELECT * FROM public.practices WHERE id = :id", id=self.id
        )[0]

    def expire(self):
        """As if the whole time had passed."""
        self.api.sql(
            "UPDATE public.practices SET started_at = now() - interval "
            "'1 hour', deadline_at = now() - interval '1 minute' "
            "WHERE id = :id", id=self.id,
        )


def stats(api, question_id):
    rows = api.sql(
        "SELECT times_presented, times_answered, times_correct, "
        "times_incorrect, times_blank, correct_streak, last_result "
        "FROM public.user_question_stats WHERE question_id = :q",
        q=question_id,
    )
    return tuple(rows[0]) if rows else None


def answered(api, **practice):
    """Started test: question 1 right, 2 wrong, 3 blank."""
    test = Attempt(api, **practice)
    assert test.start().status_code == 200
    assert test.answer(1, test.right[1]).status_code == 200
    assert test.answer(2, test.wrong[2]).status_code == 200
    return test


# --- start --------------------------------------------------------------------


def test_a1_starting_sets_the_clock_once(api):
    test = Attempt(api, time_limit_seconds=600)

    first = test.start()
    second = test.start()

    assert first.status_code == second.status_code == 200
    assert first.json()["status"] == "in_progress"
    assert (first.json()["started_at"], first.json()["deadline_at"]) == (
        second.json()["started_at"], second.json()["deadline_at"])
    row = test.row()
    assert (row.deadline_at - row.started_at).total_seconds() == 600


def test_a2_without_a_limit_there_is_no_deadline(api):
    assert Attempt(api).start().json()["deadline_at"] is None


@pytest.mark.parametrize("status", ["generating", "failed"])
def test_a3_only_a_ready_test_starts(api, status):
    test = Attempt(api, status=status)

    assert test.start().status_code == 409
    assert test.row().status == status


def test_a4_a_timed_test_hides_its_questions_until_it_starts(api):
    timed, free = Attempt(api, time_limit_seconds=600), Attempt(api)

    assert timed.get().json()["questions"] == []
    assert timed.get().json()["generated_count"] == 3
    assert len(free.get().json()["questions"]) == 3

    timed.start()

    body = timed.get().json()
    assert len(body["questions"]) == 3
    assert body["deadline_at"] and body["server_now"]


# --- answer and flag ----------------------------------------------------------


def test_a5_an_answer_can_be_changed_and_removed(api):
    test = Attempt(api)
    test.start()

    for option in (test.wrong[1], test.right[1], None):
        response = test.answer(1, option)
        assert response.json()["selected_option_id"] == option
        assert test.get().json()["questions"][0]["selected_option_id"] == option

    assert test.flag(2).json()["is_flagged"] is True
    assert test.get().json()["questions"][1]["is_flagged"] is True
    assert test.flag(2, False).json()["is_flagged"] is False


def test_a6_only_a_shown_option_of_a_question_of_the_test(api):
    test = Attempt(api)
    other = Attempt(api, user=test.user, document=test.document)
    test.start()

    assert test.answer(1, test.hidden[1]).status_code == 422
    assert test.answer(1, test.right[2]).status_code == 422
    response = api.put(
        f"/practices/{test.id}/questions/{other.question(1)}/answer",
        json={"option_id": other.right[1]}, headers=test.user.headers,
    )
    assert response.status_code == 404
    assert test.api.sql(
        "SELECT count(*) FROM public.practice_questions "
        "WHERE selected_option_id IS NOT NULL")[0][0] == 0


@pytest.mark.parametrize("body", [{}, {"option_id": 0}, {"option_id": "x"},
                                  {"option_id": 1, "is_correct": True}])
def test_a7_invalid_answer_bodies_are_422(api, body):
    test = Attempt(api)
    test.start()

    response = api.put(
        f"/practices/{test.id}/questions/{test.question(1)}/answer",
        json=body, headers=test.user.headers,
    )

    assert response.status_code == 422


def test_a8_nothing_changes_before_starting_or_after_submitting(api):
    test = Attempt(api)

    assert test.answer(1, test.right[1]).status_code == 409
    assert test.flag(1).status_code == 409
    assert test.submit().status_code == 409
    test.start()
    test.submit()
    assert test.answer(1, test.right[1]).status_code == 409
    assert test.flag(1).status_code == 409
    assert test.row().correct == 0


# --- submit -------------------------------------------------------------------


def test_b1_submitting_grades_the_test(api):
    test = answered(api)

    response = test.submit()

    assert response.status_code == 200
    body = response.json()
    assert (body["status"], body["submit_reason"]) == ("submitted", "user")
    assert (body["correct"], body["incorrect"], body["unanswered"]) == (1, 1, 1)
    # (1 - 1/2) * 10 / 3 over the 3 real questions, not the 10 asked for.
    assert body["score"] == 1.67
    assert body["accuracy_percentage"] == 33.33
    assert [r[0] for r in api.sql(
        "SELECT is_correct FROM public.practice_questions ORDER BY position"
    )] == [True, False, None]


def test_b2_without_penalty_errors_do_not_subtract(api):
    test = answered(api, penalty_mode="none")

    assert test.submit().json()["score"] == 3.33


def test_b3_statistics_count_each_result(api):
    test = answered(api)

    test.submit()

    assert stats(api, test.question(1)) == (1, 1, 1, 0, 0, 1, "correct")
    assert stats(api, test.question(2)) == (1, 1, 0, 1, 0, 0, "incorrect")
    assert stats(api, test.question(3)) == (1, 0, 0, 0, 1, 0, "blank")


def test_b4_statistics_accumulate_and_errors_reset_the_streak(api):
    first = answered(api, size=3)
    first.submit()
    streaks = []

    for choose in ("right", "right", "wrong", "right"):
        again = Attempt(api, user=first.user, document=first.document, size=1,
                     questions=first.questions[:1])
        again.start()
        again.answer(1, getattr(again, choose)[1])
        again.submit()
        streaks.append(stats(api, first.question(1))[5])

    assert streaks == [2, 3, 0, 1]
    assert stats(api, first.question(1)) == (5, 5, 4, 1, 0, 1, "correct")


def test_b5_submitting_twice_returns_the_same_result_once(api):
    test = answered(api)

    first, second = test.submit(), test.submit()

    assert first.json() == second.json()
    assert stats(api, test.question(1))[0] == 1


def test_b6_simultaneous_submissions_count_once(api, monkeypatch):
    test = answered(api)
    grade = grading.grade_practice

    def slow_grade(*args):
        threading.Event().wait(0.5)  # so the four requests overlap
        grade(*args)

    monkeypatch.setattr(grading, "grade_practice", slow_grade)

    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda _: test.submit(), range(4)))

    assert {r.status_code for r in responses} == {200}
    assert len({r.text for r in responses}) == 1
    assert stats(api, test.question(1))[0] == 1


def test_b7_an_answer_arriving_during_the_grading_is_not_written(
    api, monkeypatch
):
    test = answered(api)
    grading_now, answer_sent = threading.Event(), threading.Event()
    grade = grading.grade_practice
    late = []

    def slow_grade(*args):
        grade(*args)
        grading_now.set()          # graded but not committed yet
        answer_sent.wait(timeout=5)
        threading.Event().wait(0.5)  # let the answer reach the lock

    monkeypatch.setattr(grading, "grade_practice", slow_grade)

    def answer_late():
        grading_now.wait(timeout=5)
        answer_sent.set()
        late.append(test.answer(3, test.right[3]))

    thread = threading.Thread(target=answer_late)
    thread.start()
    result = test.submit()
    thread.join(timeout=10)

    assert result.json()["unanswered"] == 1
    assert late[0].status_code == 409
    assert test.api.sql(
        "SELECT selected_option_id FROM public.practice_questions "
        "WHERE practice_id = :p AND position = 3", p=test.id)[0][0] is None


# --- time -----------------------------------------------------------------------


def test_c1_reading_an_expired_test_computes_it_and_writes_nothing(api):
    test = answered(api, time_limit_seconds=600)
    test.expire()

    body = test.get().json()
    listed = api.get("/practices", headers=test.user.headers).json()["items"]

    assert (body["status"], body["submit_reason"]) == ("submitted", "timeout")
    assert_no_solution(test.get())
    assert (listed[0]["status"], listed[0]["submit_reason"],
            listed[0]["score"]) == ("submitted", "timeout", None)
    assert listed[0]["submitted_at"] == body["deadline_at"]
    assert (test.row().status, test.row().score) == ("in_progress", None)
    assert stats(api, test.question(1)) is None


@pytest.mark.parametrize("write", [
    lambda t: t.answer(3, t.right[3]),
    lambda t: t.flag(3),
])
def test_c2_writing_after_the_deadline_is_409_and_grades_it(api, write):
    test = answered(api, time_limit_seconds=600)
    test.expire()

    assert write(test).status_code == 409

    row = test.row()
    assert (row.status, row.submit_reason, row.unanswered) == (
        "submitted", "timeout", 1)
    assert row.submitted_at == row.deadline_at


def test_c3_submitting_after_the_deadline_is_a_timeout(api):
    test = answered(api, time_limit_seconds=600)
    test.expire()

    body = test.submit().json()

    assert body["submit_reason"] == "timeout"
    assert test.row().submitted_at == test.row().deadline_at


def test_c4_the_review_of_an_expired_test_grades_it_once(api):
    test = answered(api, time_limit_seconds=600)
    test.expire()

    first, second = test.get("/review"), test.get("/review")

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert first.json()["submit_reason"] == "timeout"
    assert stats(api, test.question(1))[0] == 1


def test_c5_starting_an_expired_test_again_reports_it_as_submitted(api):
    test = answered(api, time_limit_seconds=600)
    test.expire()

    assert test.start().json()["status"] == "submitted"


def test_c6_the_watchdog_grades_every_expired_test_and_only_those(api):
    expired = answered(api, time_limit_seconds=600)
    other_user = answered(api, time_limit_seconds=600)
    running = answered(api, time_limit_seconds=600)
    unlimited = answered(api)
    expired.expire()
    other_user.expire()
    assert attempts.grade_expired in jobs.MAINTENANCE_TASKS

    attempts.grade_expired()
    attempts.grade_expired()

    assert [t.row().status for t in (expired, other_user, running, unlimited)
            ] == ["submitted", "submitted", "in_progress", "in_progress"]
    assert stats(api, expired.question(1))[0] == 1


def test_c7_one_broken_test_does_not_stop_the_others(api, monkeypatch):
    broken = answered(api, time_limit_seconds=600)
    fine = answered(api, time_limit_seconds=600)
    broken.expire()
    fine.expire()
    grade = grading.grade_practice

    def failing(connection, user_id, practice, timed_out):
        if practice.id == broken.id:
            raise RuntimeError("boom")
        grade(connection, user_id, practice, timed_out)

    monkeypatch.setattr(grading, "grade_practice", failing)

    attempts.grade_expired()

    assert (broken.row().status, fine.row().status) == (
        "in_progress", "submitted")


# --- review, history and what must not leak ---------------------------------------


def test_d1_the_review_carries_the_solution_and_the_source(api):
    test = answered(api)
    test.flag(2)
    test.submit()

    body = test.get("/review").json()

    assert (body["score"], body["option_count"]) == (1.67, 3)
    first, second, third = body["questions"]
    assert [o["id"] for o in first["options"]] == [
        test.wrong[1], test.right[1], test.questions[0][1][2]]
    assert (first["selected_option_id"], first["correct_option_id"],
            first["is_correct"]) == (test.right[1], test.right[1], True)
    assert (second["is_correct"], second["is_flagged"]) == (False, True)
    assert (third["selected_option_id"], third["is_correct"]) == (None, None)
    assert first["explanation"] == SOLUTION
    filename = api.sql("SELECT filename FROM public.documents "
                       "WHERE id = :d", d=test.document)[0][0]
    assert first["sources"] == [
        {"document_name": filename, "page_numbers": [2], "quote": QUOTE}]


def test_d2_nothing_before_submitting_carries_the_solution(api):
    test = Attempt(api)

    responses = [test.get(), test.start()]
    responses += [test.answer(1, test.right[1]), test.flag(1), test.get()]

    for response in responses:
        assert response.status_code == 200
        assert SOLUTION not in response.text and QUOTE not in response.text
        assert "correct_option_id" not in response.text
        assert "is_correct" not in response.text
    assert test.get("/review").status_code == 409
    assert_no_solution(test.get())
    test.submit()
    assert_no_solution(test.get())  # not even afterwards from this route


@pytest.mark.parametrize("status", ["generating", "ready", "failed"])
def test_d3_there_is_no_review_of_an_unfinished_test(api, status):
    assert Attempt(api, status=status).get("/review").status_code == 409


def test_d4_another_users_test_is_404_everywhere_and_untouched(api):
    test = answered(api)
    bob = api.new_user()
    intruder = Attempt(api, user=bob)
    base = f"/practices/{test.id}"
    question = f"{base}/questions/{test.question(1)}"

    responses = [
        api.get(base, headers=bob.headers),
        api.post(f"{base}/start", headers=bob.headers),
        api.put(f"{question}/answer", json={"option_id": test.wrong[1]},
                headers=bob.headers),
        api.patch(question, json={"is_flagged": True}, headers=bob.headers),
        api.post(f"{base}/submit", headers=bob.headers),
        api.get(f"{base}/review", headers=bob.headers),
    ]

    assert [r.status_code for r in responses] == [404] * 6
    assert test.row().status == "in_progress"
    history = api.get("/practices", headers=bob.headers).json()
    assert [item["id"] for item in history["items"]] == [intruder.id]


def test_d5_every_new_route_needs_a_token(api):
    test = Attempt(api)
    base = f"/practices/{test.id}"

    assert api.get("/practices").status_code == 401
    assert api.post(f"{base}/start").status_code == 401
    assert api.post(f"{base}/submit").status_code == 401
    assert api.get(f"{base}/review").status_code == 401


def test_d6_history_is_newest_first_filtered_and_paged(api):
    done = answered(api)
    done.submit()
    pending = Attempt(api, user=done.user, document=done.document)
    failed = Attempt(api, user=done.user, document=done.document, size=0,
                  status="failed")

    def listed(query=""):
        body = api.get(f"/practices{query}", headers=done.user.headers).json()
        return body["total"], [item["id"] for item in body["items"]]

    assert listed() == (3, [failed.id, pending.id, done.id])
    assert listed("?limit=2") == (3, [failed.id, pending.id])
    assert listed("?limit=2&offset=2") == (3, [done.id])
    assert listed("?status=submitted") == (1, [done.id])
    item = api.get("/practices?status=submitted",
                   headers=done.user.headers).json()["items"][0]
    assert (item["question_count"], item["requested_question_count"],
            item["score"]) == (3, 10, 1.67)


def test_d8_history_names_the_documents_even_deleted_ones(api):
    test = Attempt(api)
    with api.engine.begin() as connection:
        builder = Builder(connection)
        other = builder.document(test.user.id, file_sha256="b" * 64,
                                 filename="anexo.pdf")
    api.sql(
        "INSERT INTO public.practice_documents (user_id, practice_id, "
        "document_id) VALUES (:u, :p, :a), (:u, :p, :b)",
        u=test.user.id, p=test.id, a=test.document, b=other,
    )
    filename = api.sql("SELECT filename FROM public.documents "
                       "WHERE id = :d", d=test.document)[0][0]
    api.sql("UPDATE public.documents SET deleted_at = now() WHERE id = :d",
            d=other)

    item = api.get("/practices", headers=test.user.headers).json()["items"][0]

    assert item["document_names"] == sorted(["anexo.pdf", filename])


@pytest.mark.parametrize("query", ["?limit=0", "?limit=101", "?offset=-1",
                                   "?status=expired"])
def test_d7_invalid_history_parameters_are_422(api, query):
    user = api.new_user()

    response = api.get(f"/practices{query}", headers=user.headers)

    assert response.status_code == 422


# --- the time and penalty of a new test -------------------------------------------


@pytest.mark.parametrize("extra, expected", [
    ({}, ("end", "none", 900)),                       # the profile's
    ({"time_limit_seconds": None}, ("end", "none", None)),
    ({"time_limit_seconds": 60, "penalty_mode": "standard"},
     ("end", "standard", 60)),
])
def test_e1_time_and_penalty_come_from_the_request_or_the_profile(
    api, monkeypatch, extra, expected
):
    monkeypatch.setattr(jobs, "run_job", lambda job_id: None)
    user = api.new_user()
    api.get("/me", headers=user.headers)
    api.sql("UPDATE public.user_profiles SET default_penalty_mode = 'none', "
            "default_time_limit_seconds = 900, "
            "default_correction_mode = 'immediate' WHERE user_id = :u",
            u=user.id)
    with api.engine.begin() as connection:
        builder = Builder(connection)
        document = builder.document(user.id)
        builder.chunk(document, number=1, page_numbers=[1], content="x")

    response = api.post(
        "/practices",
        json={"document_ids": [document], "question_count": 1, **extra},
        headers=user.headers,
    )

    assert response.status_code == 202, response.text
    stored = api.sql("SELECT correction_mode, penalty_mode, "
                     "time_limit_seconds FROM public.practices")[0]
    assert tuple(stored) == expected


@pytest.mark.parametrize("extra", [
    {"time_limit_seconds": 0}, {"time_limit_seconds": 10801},
    {"penalty_mode": "custom"}, {"correction_mode": "immediate"},
])
def test_e2_invalid_time_or_penalty_is_422(api, extra):
    user = api.new_user()

    response = api.post(
        "/practices",
        json={"document_ids": [1], "question_count": 1, **extra},
        headers=user.headers,
    )

    assert response.status_code == 422
