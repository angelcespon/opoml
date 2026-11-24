"""T1-T13: folders (/topics) against the local opoml_test database."""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from v2_support import Builder


def make(api, user, name, parent_id=None):
    response = api.post(
        "/topics", json={"name": name, "parent_id": parent_id},
        headers=user.headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def chain(api, user, names):
    """Create nested folders; returns their ids from the root down."""
    ids, parent = [], None
    for name in names:
        parent = make(api, user, name, parent)
        ids.append(parent)
    return ids


def parent_of(api, topic_id):
    return api.sql("SELECT parent_id FROM public.topics WHERE id = :id",
                   id=topic_id)[0][0]


def test_t1_create_and_list_only_my_folders(api):
    alice, bob = api.new_user(), api.new_user()
    root = make(api, alice, "Law")
    child = make(api, alice, "Constitution", root)
    make(api, bob, "Bob's folder")

    response = api.get("/topics", headers=alice.headers)

    assert response.status_code == 200
    topics = {t["id"]: t for t in response.json()}
    assert set(topics) == {root, child}
    assert topics[root]["parent_id"] is None
    assert topics[child]["parent_id"] == root


@pytest.mark.parametrize(
    "name", ["", "   ", "\t\n", "x" * 101, None],
)
def test_t2_invalid_names_are_422(api, name):
    alice = api.new_user()

    response = api.post("/topics", json={"name": name}, headers=alice.headers)

    assert response.status_code == 422


def test_t2_name_is_trimmed_and_100_chars_are_allowed(api):
    alice = api.new_user()

    padded = api.post("/topics", json={"name": "  Law  "}, headers=alice.headers)
    longest = api.post(
        "/topics", json={"name": "x" * 100}, headers=alice.headers
    )

    assert padded.status_code == 201
    assert padded.json()["name"] == "Law"
    assert longest.status_code == 201


def test_t2_unknown_field_is_422(api):
    alice = api.new_user()

    response = api.post(
        "/topics", json={"name": "Law", "color": "red"}, headers=alice.headers
    )

    assert response.status_code == 422


def test_t3_duplicate_names(api):
    alice, bob = api.new_user(), api.new_user()
    law = make(api, alice, "Law")
    make(api, alice, "Civil", law)

    same_parent = api.post(
        "/topics", json={"name": "Civil", "parent_id": law},
        headers=alice.headers,
    )
    two_roots = api.post("/topics", json={"name": "Law"}, headers=alice.headers)

    assert same_parent.status_code == 409
    assert two_roots.status_code == 409

    # Same name under another parent, or for another user, is fine.
    other_parent = make(api, alice, "Other")
    assert make(api, alice, "Civil", other_parent)
    assert make(api, bob, "Law")


def test_t4_parent_of_another_user_or_missing_is_404(api):
    alice, bob = api.new_user(), api.new_user()
    bobs = make(api, bob, "Bob")

    foreign = api.post(
        "/topics", json={"name": "x", "parent_id": bobs}, headers=alice.headers
    )
    missing = api.post(
        "/topics", json={"name": "x", "parent_id": 999999},
        headers=alice.headers,
    )

    assert foreign.status_code == 404
    assert missing.status_code == 404
    assert api.sql("SELECT count(*) FROM public.topics "
                   "WHERE user_id = :u", u=alice.id)[0][0] == 0


def test_t5_depth_limit_is_five_levels(api):
    alice = api.new_user()
    ids = chain(api, alice, ["l1", "l2", "l3", "l4", "l5"])

    too_deep = api.post(
        "/topics", json={"name": "l6", "parent_id": ids[-1]},
        headers=alice.headers,
    )

    assert too_deep.status_code == 422


def test_t6_rename(api):
    alice, bob = api.new_user(), api.new_user()
    law = make(api, alice, "Law")
    make(api, alice, "Civil")
    bobs = make(api, bob, "Bob")

    ok = api.patch(f"/topics/{law}", json={"name": " Public law "},
                   headers=alice.headers)
    duplicate = api.patch(f"/topics/{law}", json={"name": "Civil"},
                          headers=alice.headers)
    foreign = api.patch(f"/topics/{bobs}", json={"name": "Mine now"},
                        headers=alice.headers)
    missing = api.patch("/topics/999999", json={"name": "x"},
                        headers=alice.headers)

    assert ok.status_code == 200
    assert ok.json()["name"] == "Public law"
    assert duplicate.status_code == 409
    assert foreign.status_code == 404
    assert missing.status_code == 404
    assert api.sql("SELECT name FROM public.topics WHERE id = :i",
                   i=bobs)[0][0] == "Bob"


@pytest.mark.parametrize(
    "body", [{}, {"name": None}, {"name": "  "}, {"color": "red"}],
)
def test_t6_invalid_patch_bodies_are_422(api, body):
    alice = api.new_user()
    law = make(api, alice, "Law")

    response = api.patch(f"/topics/{law}", json=body, headers=alice.headers)

    assert response.status_code == 422


def test_t6_id_zero_is_422(api):
    alice = api.new_user()

    response = api.patch("/topics/0", json={"name": "x"}, headers=alice.headers)

    assert response.status_code == 422


def test_t7_delete_removes_subtree_but_not_documents(api):
    alice = api.new_user()
    root, child = chain(api, alice, ["root", "child"])
    with api.engine.begin() as connection:
        builder = Builder(connection)
        document = builder.document(alice.id)
        builder.insert("document_topics", user_id=alice.id,
                       document_id=document, topic_id=child)

    response = api.delete(f"/topics/{root}", headers=alice.headers)

    assert response.status_code == 204
    assert api.sql("SELECT count(*) FROM public.topics "
                   "WHERE user_id = :u", u=alice.id)[0][0] == 0
    assert api.sql("SELECT count(*) FROM public.document_topics")[0][0] == 0
    assert api.sql("SELECT count(*) FROM public.documents "
                   "WHERE id = :d", d=document)[0][0] == 1
    assert api.delete(f"/topics/{root}", headers=alice.headers).status_code == 404


def test_t8_without_token_is_401_and_changes_nothing(api):
    alice = api.new_user()
    law = make(api, alice, "Law")

    responses = [
        api.get("/topics"),
        api.post("/topics", json={"name": "x"}),
        api.patch(f"/topics/{law}", json={"name": "x"}),
        api.delete(f"/topics/{law}"),
    ]

    assert [r.status_code for r in responses] == [401, 401, 401, 401]
    assert api.sql("SELECT name FROM public.topics")[0][0] == "Law"
    assert api.sql("SELECT count(*) FROM public.topics")[0][0] == 1


def test_t9_isolation_between_users(api):
    alice, bob = api.new_user(), api.new_user()
    bobs = make(api, bob, "Bob")

    assert api.patch(f"/topics/{bobs}", json={"name": "x"},
                     headers=alice.headers).status_code == 404
    assert api.delete(f"/topics/{bobs}",
                      headers=alice.headers).status_code == 404
    assert api.get("/topics", headers=alice.headers).json() == []
    assert api.sql("SELECT name FROM public.topics WHERE id = :i",
                   i=bobs)[0][0] == "Bob"


def test_t10_simultaneous_creation_of_the_same_name(api):
    alice = api.new_user()

    def create():
        return api.post("/topics", json={"name": "Law"},
                        headers=alice.headers).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(lambda _: create(), range(2)))

    assert statuses == [201, 409]


def test_t11_move_to_another_parent_to_root_and_with_rename(api):
    alice = api.new_user()
    law, civil, penal = chain(api, alice, ["Law", "Civil", "Penal"])
    other = make(api, alice, "Other")

    to_other = api.patch(f"/topics/{civil}", json={"parent_id": other},
                         headers=alice.headers)
    to_root = api.patch(f"/topics/{civil}", json={"parent_id": None},
                        headers=alice.headers)
    both = api.patch(f"/topics/{civil}",
                     json={"parent_id": law, "name": "Civil law"},
                     headers=alice.headers)

    assert to_other.status_code == 200 and to_other.json()["parent_id"] == other
    assert to_root.status_code == 200 and to_root.json()["parent_id"] is None
    assert both.status_code == 200
    assert both.json()["parent_id"] == law
    assert both.json()["name"] == "Civil law"
    # The subfolder moved together with its folder.
    assert parent_of(api, penal) == civil


def test_t11_move_into_itself_or_a_descendant_is_422(api):
    alice = api.new_user()
    law, civil, penal = chain(api, alice, ["Law", "Civil", "Penal"])

    into_itself = api.patch(f"/topics/{law}", json={"parent_id": law},
                            headers=alice.headers)
    into_descendant = api.patch(f"/topics/{law}", json={"parent_id": penal},
                                headers=alice.headers)

    assert into_itself.status_code == 422
    assert into_descendant.status_code == 422
    assert parent_of(api, law) is None


def test_t11_move_target_of_another_user_or_missing_is_404(api):
    alice, bob = api.new_user(), api.new_user()
    law = make(api, alice, "Law")
    bobs = make(api, bob, "Bob")

    foreign = api.patch(f"/topics/{law}", json={"parent_id": bobs},
                        headers=alice.headers)
    missing = api.patch(f"/topics/{law}", json={"parent_id": 999999},
                        headers=alice.headers)

    assert foreign.status_code == 404
    assert missing.status_code == 404
    assert parent_of(api, law) is None


def test_t12_moving_a_subtree_cannot_exceed_five_levels(api):
    alice = api.new_user()
    x, x1, x2 = chain(api, alice, ["x", "x1", "x2"])           # height 3
    p1, p2, p3, p4 = chain(api, alice, ["p1", "p2", "p3", "p4"])

    too_deep = api.patch(f"/topics/{x}", json={"parent_id": p4},
                         headers=alice.headers)  # 4 + 3 = 7
    exactly_five = api.patch(f"/topics/{x}", json={"parent_id": p2},
                             headers=alice.headers)  # 2 + 3 = 5

    assert too_deep.status_code == 422
    assert exactly_five.status_code == 200


def test_t12_move_with_a_repeated_name_at_the_destination_is_409(api):
    alice = api.new_user()
    law = make(api, alice, "Law")
    make(api, alice, "Civil", law)
    civil_root = make(api, alice, "Civil")

    response = api.patch(f"/topics/{civil_root}", json={"parent_id": law},
                         headers=alice.headers)

    assert response.status_code == 409
    assert parent_of(api, civil_root) is None


def test_t13_structure_changes_wait_for_the_users_lock(api):
    """Deterministic proof that PATCH and POST take the per-user lock.

    The race itself is too quick to provoke reliably, so the test holds the
    lock by hand: the user's own request must wait, another user's must not.
    """
    from app.topics import lock_topic_structure

    alice, bob = api.new_user(), api.new_user()
    law = make(api, alice, "Law")

    holder = api.engine.connect()
    transaction = holder.begin()
    pool = ThreadPoolExecutor(max_workers=3)
    try:
        lock_topic_structure(holder, alice.id)

        rename = pool.submit(
            api.patch, f"/topics/{law}", json={"name": "Renamed"},
            headers=alice.headers,
        )
        create = pool.submit(
            api.post, "/topics", json={"name": "New"}, headers=alice.headers,
        )
        others = pool.submit(
            api.post, "/topics", json={"name": "Bob's"}, headers=bob.headers,
        )

        assert others.result(timeout=5).status_code == 201
        time.sleep(0.5)
        assert not rename.done()
        assert not create.done()
    finally:
        transaction.commit()
        holder.close()

    assert rename.result(timeout=5).status_code == 200
    assert create.result(timeout=5).status_code == 201
    pool.shutdown()


def test_t13_simultaneous_moves_never_create_a_cycle(api):
    alice = api.new_user()
    a = make(api, alice, "A")
    b = make(api, alice, "B")

    def move(topic, parent):
        return api.patch(f"/topics/{topic}", json={"parent_id": parent},
                         headers=alice.headers).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(move, a, b)
        second = pool.submit(move, b, a)
        statuses = sorted([first.result(), second.result()])

    assert statuses == [200, 422]
    parents = dict(api.sql("SELECT id, parent_id FROM public.topics"))
    assert not (parents[a] == b and parents[b] == a)
