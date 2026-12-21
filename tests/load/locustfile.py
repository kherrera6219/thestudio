"""Locust load profile for theStudio: create a draft production, then read it.

Nothing here calls a media provider, so a load run spends no generation money.
Run: ``locust -f tests/load/locustfile.py --host http://localhost:8200``
(set ``X-API-Key`` through ``STUDIO_LOAD_API_KEY``).
"""

import os

from locust import HttpUser, between, task


class ProductionLoadUser(HttpUser):
    wait_time = between(1, 2)

    def on_start(self) -> None:
        key = os.getenv("STUDIO_LOAD_API_KEY", "").strip()
        if key:
            self.client.headers["X-API-Key"] = key

    @task
    def create_and_read_production(self) -> None:
        create = self.client.post(
            "/v1/productions",
            json={
                "title": "Load test production",
                "tier": "short",
                "target_runtime_s": 60,
                "metadata": {"source": "locust"},
            },
        )
        if create.status_code >= 400:
            return
        production_id = create.json().get("production_id")
        if not production_id:
            return
        self.client.get(f"/v1/productions/{production_id}")
        self.client.get("/v1/productions?limit=20")
