import time
import pytest

def test_group_lifecycle(client):
    ts = int(time.time())
    user1_email = f"group_owner_{ts}@expirify.test"
    user2_email = f"group_member_{ts}@expirify.test"

    # User 1 Signup
    r1 = client.post("/signup", json={"name": "Owner User", "email": user1_email, "password": "Password123"})
    token1 = r1.json()["access_token"]
    headers1 = {"Authorization": f"Bearer {token1}"}

    # User 2 Signup
    r2 = client.post("/signup", json={"name": "Member User", "email": user2_email, "password": "Password123"})
    token2 = r2.json()["access_token"]
    user2_id = r2.json()["user"]["id"]
    headers2 = {"Authorization": f"Bearer {token2}"}

    # Create Group
    r_grp = client.post("/groups/create", json={"name": "Family Pantry", "group_type": "Home"}, headers=headers1)
    assert r_grp.status_code == 200
    grp_data = r_grp.json()
    invite_code = grp_data["invite_code"]
    group_id = grp_data["id"]

    # The creator is already a member of the new group.
    r_owner_rejoin = client.post("/lists/join", json={"join_code": invite_code}, headers=headers1)
    assert r_owner_rejoin.status_code == 409
    assert r_owner_rejoin.json()["detail"] == "You are already a member of this list."

    # Join Group with invite code
    r_join = client.post("/groups/join", json={"invite_code": invite_code}, headers=headers2)
    assert r_join.status_code == 200
    assert r_join.json()["id"] == group_id

    # Existing members are warned when they try to join again.
    r_member_rejoin = client.post("/groups/join", json={"invite_code": invite_code}, headers=headers2)
    assert r_member_rejoin.status_code == 409
    assert r_member_rejoin.json()["detail"] == "You are already a member of this list."

    # Get Single Group Details
    r_single = client.get(f"/groups/{group_id}", headers=headers2)
    assert r_single.status_code == 200
    assert r_single.json()["name"] == "Family Pantry"
    assert r_single.json()["member_count"] == 2

    # Update Group (Authorized - Owner/Admin)
    r_upd = client.put(f"/groups/{group_id}", json={"name": "Updated Family Pantry"}, headers=headers1)
    assert r_upd.status_code == 200
    assert r_upd.json()["name"] == "Updated Family Pantry"

    # Update Group (Unauthorized - Regular Member)
    r_upd_unauth = client.put(f"/groups/{group_id}", json={"name": "Hacked Name"}, headers=headers2)
    assert r_upd_unauth.status_code == 403

    # Promote Member to Admin
    r_role = client.put(f"/groups/{group_id}/members/{user2_id}", json={"role": "admin"}, headers=headers1)
    assert r_role.status_code == 200
    assert r_role.json()["role"] == "admin"

    # List User Groups
    r_list = client.get("/groups", headers=headers2)
    assert r_list.status_code == 200
    group_ids = [g["id"] for g in r_list.json()]
    assert group_id in group_ids

    # List Group Members (Authorized for member)
    r_members = client.get(f"/groups/{group_id}/members", headers=headers2)
    assert r_members.status_code == 200
    assert len(r_members.json()) == 2

    # Unauthorized User attempting to list members
    user3_email = f"outsider_{ts}@expirify.test"
    r3 = client.post("/signup", json={"name": "Outsider User", "email": user3_email, "password": "Password123"})
    token3 = r3.json()["access_token"]
    headers3 = {"Authorization": f"Bearer {token3}"}

    r_unauth_members = client.get(f"/groups/{group_id}/members", headers=headers3)
    assert r_unauth_members.status_code == 403

    # Leave Group (User 2 leaves)
    r_leave = client.post(f"/groups/{group_id}/leave", headers=headers2)
    assert r_leave.status_code == 200

    # Delete Group (Owner)
    r_del = client.delete(f"/groups/{group_id}", headers=headers1)
    assert r_del.status_code == 200

