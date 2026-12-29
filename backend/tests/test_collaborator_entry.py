"""Collaborator selection is an entry preference, never a workspace permission."""

from app.db.models.workspace import WorkspaceMember, WorkspaceRole


def test_only_platform_admin_can_set_collaborator_mode(
    client, headers, actors, db_session
):
    user = actors[0][0]
    user.email = "collaborator@example.com"
    db_session.commit()
    response = client.patch(
        f"/api/v1/users/{user.id}", headers=headers(0), json={"is_collaborator": True}
    )
    assert response.status_code == 403
    db_session.refresh(user)
    assert not user.is_collaborator
    result = client.patch(
        f"/api/v1/users/{user.id}", headers=headers(2), json={"is_collaborator": True}
    )
    assert result.status_code == 200, result.text
    assert result.json()["is_collaborator"] is True
    assert (
        client.get("/api/v1/auth/me", headers=headers(0)).json()["is_collaborator"]
        is True
    )
    assert (
        client.patch(
            f"/api/v1/users/{user.id}",
            headers=headers(2),
            json={"is_collaborator": None},
        ).status_code
        == 422
    )


def test_collaborator_workspaces_are_still_membership_scoped(
    client, headers, actors, db_session
):
    user = actors[0][0]
    user.email = "collaborator@example.com"
    db_session.commit()
    user.is_collaborator = True
    db_session.commit()
    response = client.get("/api/v1/auth/account/workspaces", headers=headers(0))
    assert response.status_code == 200, response.text
    assert {row["id"] for row in response.json()} == {actors[1][0].id}
    assert (
        client.get(
            f"/api/v1/agency/projects?workspace_id={actors[1][1].id}",
            headers=headers(0),
        ).status_code
        == 403
    )
    assert client.get("/api/v1/auth/account/workspaces").status_code == 401


def test_account_workspace_data_capability_follows_workspace_membership(
    client, headers, actors, db_session
):
    users, workspaces = actors
    own, other = workspaces
    db_session.add(WorkspaceMember(workspace_id=other.id, user_id=users[3].id, role=WorkspaceRole.ADMIN))
    db_session.commit()
    path = "/api/v1/auth/account/workspaces"

    def capabilities(actor):
        response = client.get(path, headers=headers(actor))
        assert response.status_code == 200
        return {row["id"]: row["can_manage_data"] for row in response.json()}

    assert capabilities(0) == {own.id: True}
    assert capabilities(2) == {}
    assert capabilities(3) == {own.id: False, other.id: True}
    other.is_suspended = True
    db_session.commit()
    assert capabilities(3) == {own.id: False, other.id: False}


def test_workspace_admin_can_revoke_pending_invites_before_login(
    client, headers, actors, db_session, monkeypatch
):
    from app.core.security import get_password_hash
    from app.db.models.user import User, Role
    from app.services.email_service import email_service

    monkeypatch.setattr(email_service, "api_key", "")
    workspace = actors[1][0]
    password = "Invitation-Fixture-58!"
    cancelled, accepted = (
        User(email=email, full_name=name, role=Role.PM, is_active=True,
             is_whitelisted=True, hashed_password=get_password_hash(password))
        for email, name in (
            ("cancelled-invite@example.com", "Cancelled invitation fixture"),
            ("accepted-invite@example.com", "Accepted invitation fixture"),
        )
    )
    db_session.add_all([cancelled, accepted])
    db_session.commit()
    path = f"/api/v1/workspaces/{workspace.id}/invites"
    owner_headers = headers(0)

    first = client.post(path, headers=owner_headers, json={"email": cancelled.email, "role": "viewer"})
    assert first.status_code == 201, first.text
    listing = client.get(path, headers=owner_headers)
    assert listing.headers["cache-control"] == "no-store"
    assert listing.json()["items"][0]["email"] == cancelled.email
    assert client.get(path, headers=headers(3)).status_code == 403
    assert client.delete(f"{path}/{first.json()['id']}", headers=owner_headers).status_code == 204
    assert client.get(path, headers=owner_headers).json()["items"] == []

    second = client.post(path, headers=owner_headers, json={"email": accepted.email, "role": "viewer"})
    assert second.status_code == 201, second.text
    for user in (cancelled, accepted):
        response = client.post("/api/v1/auth/login", json={"email": user.email, "password": password})
        assert response.status_code == 200, response.text

    assert db_session.query(WorkspaceMember).filter_by(workspace_id=workspace.id, user_id=cancelled.id).count() == 0
    member = db_session.query(WorkspaceMember).filter_by(workspace_id=workspace.id, user_id=accepted.id).one()
    assert member.role == WorkspaceRole.VIEWER
    assert client.delete(f"{path}/{second.json()['id']}", headers=owner_headers).status_code == 409
    assert client.get(path, headers=owner_headers).json()["items"][0]["claimed"] is True


def test_global_user_management_is_platform_only_and_reactivation_never_revives_sessions(
    client, headers, actors, db_session
):
    for i, user in enumerate(actors[0]):
        user.email = f"platform-test-{i}@example.com"
    from app.core.security import get_password_hash

    user = actors[0][3]
    password = "Initial-Account-57!"
    user.hashed_password = get_password_hash(password)
    db_session.commit()
    token = headers(3)
    admin = headers(2)
    assert client.get("/api/v1/users", headers=headers(0)).status_code == 403
    assert client.get(f"/api/v1/users/{user.id}", headers=headers(0)).status_code == 403
    assert (
        client.patch(
            f"/api/v1/users/{user.id}", headers=headers(0), json={"is_active": False}
        ).status_code
        == 403
    )
    assert (
        client.delete(f"/api/v1/users/{user.id}", headers=headers(0)).status_code == 403
    )
    assert client.get("/api/v1/users", headers=admin).status_code == 200
    assert (
        client.patch(
            f"/api/v1/users/{actors[0][2].id}", headers=admin, json={"is_active": False}
        ).status_code
        == 409
    )
    result = client.patch(
        f"/api/v1/users/{user.id}", headers=admin, json={"is_active": False}
    )
    assert result.status_code == 200, result.text
    assert client.get("/api/v1/auth/me", headers=token).status_code == 403
    assert (
        client.patch(
            f"/api/v1/users/{user.id}", headers=admin, json={"is_active": True}
        ).status_code
        == 200
    )
    assert client.get("/api/v1/auth/me", headers=token).status_code == 401
    login = client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": password}
    )
    assert login.status_code == 200, login.text
    assert (
        client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer " + login.json()["access_token"]},
        ).status_code
        == 200
    )
    duplicate = client.patch(
        f"/api/v1/users/{user.id}",
        headers=admin,
        json={"email": actors[0][0].email.upper()},
    )
    assert duplicate.status_code == 409, duplicate.text
