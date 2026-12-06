def sign_in(client, email="dispatcher@demo.local", password="greenlogistics"):
    """Sign the test client in as one of the demo accounts."""
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    client.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return client
