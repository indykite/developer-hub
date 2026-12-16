# Copyright (c) 2026 IndyKite
import json
from pathlib import Path

from app import lane

GRAPH = json.loads((Path(__file__).resolve().parent.parent / "data" / "people.json").read_text(encoding="utf-8"))


def test_every_person_names_workflows_that_exist():
    """Every person names workflows that exist."""
    known = {workflow["id"] for workflow in GRAPH["workflows"]}
    for person in GRAPH["people"]:
        assert set(person["workflows"]) <= known, person["name"]


def test_every_workflow_path_is_made_of_services_behind_a_gateway():
    """Every workflow path is made of services behind a gateway, and starts at the entry agent."""
    for workflow in GRAPH["workflows"]:
        assert workflow["path"][0] == "concierge"
        assert set(workflow["path"]) <= set(lane.GATEWAYS), workflow["id"]
