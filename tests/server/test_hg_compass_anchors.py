from fastapi import FastAPI
from fastapi.testclient import TestClient

from openviking.retrieve.compass_topology import CompassNode
from openviking.retrieve.read_write_decoupling import KnowledgeDeskManager
from openviking.server.auth import get_request_context
from openviking.server.identity import RequestContext, Role
from openviking.server.routers.hg_compass import router as hg_compass_router
from openviking_cli.session.user_id import UserIdentifier


def test_hg_compass_anchors_endpoint():
    app = FastAPI()
    app.include_router(hg_compass_router)
    app.dependency_overrides[get_request_context] = lambda: RequestContext(
        user=UserIdentifier(account_id="acct_test", user_id="user_test"),
        role=Role.USER,
    )
    client = TestClient(app)

    manager = KnowledgeDeskManager.get_instance()
    nav = manager.get_serving_navigator()
    original_nodes = dict(nav._nodes)
    try:
        nav._nodes.clear()
        empty_resp = client.get("/api/v1/rag/compass/anchors")
        assert empty_resp.status_code == 200
        assert empty_resp.json() == {"anchors": []}

        nav.add_node(
            CompassNode(
                node_id="root_1",
                title="Root Anchor",
                content_snippet="Summary",
                depth=0,
            )
        )
        nav.add_node(
            CompassNode(
                node_id="child_1",
                title="Child Node",
                content_snippet="Detail",
                depth=1,
                parent_id="root_1",
            )
        )
        pop_resp = client.get("/api/v1/rag/compass/anchors")
        assert pop_resp.status_code == 200
        assert pop_resp.json() == {"anchors": [{"id": "root_1", "label": "Root Anchor"}]}
    finally:
        nav._nodes.clear()
        nav._nodes.update(original_nodes)
