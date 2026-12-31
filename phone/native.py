"""Reopen one native ReAct run using the public SDK and the upstream scripted provider."""
from tests.test_runs_stream import leaky_tool
from fastapi.testclient import TestClient
from fastapi import FastAPI
from jarvis.api.v1.runs import router
from jarvis import hexagon_bridge as bridge
from hexagon import Hexagon,HexagonError
import time,uuid,secrets

def test_live(with_admin_key,admin_key,leaky_tool):
    client = Hexagon.local()
    instance=uuid.uuid4()
    binding=secrets.token_bytes(32)
    def phone():
        app=FastAPI()
        app.include_router(router,prefix="/api/v1")
        bridge.install(app,client,HexagonError,instance=instance,binding_key=binding)
        return TestClient(app,headers={"X-API-Key":admin_key})
    base="/api/v1/mobile/project/hexagon"
    with phone() as p:
        record=p.post("/api/v1/runs",json={"device_id":"AB12CD","workspace":"shop","intent":"show the service key"}).json()
        rid=record["id"]
        body=dict(message=record["intent"],workspace_root=record["workspace"],pairing_code=record["device_id"],run_id=rid)
        path=base+"/react/"+rid
        reply=p.post(path,json=body)
        assert reply.status_code==202,reply.text
        ref=reply.json()
        for _ in range(80):
            if client.external_run(ref["run"])['state']!='running':break
            time.sleep(.1)
        assert client.external_run(ref["run"])['state']=='completed'
    with phone() as p:
        assert p.post(path,json=body).json()==ref
        assert p.post(path,json=body|{"message":"another intent"}).status_code==409
        assert p.post(path,json=body|{"pairing_code":"WRONG1"}).status_code==404
        native=p.get("/api/v1/runs/"+rid).json()
        assert native["run"]["status"]=="completed"
        assert len([e for e in native["events"] if e["type"]=="tool_call"])==1
        saved=p.get(base+"/"+ref["run"]+"/events?after=0").json()
        assert "README.md" not in str(saved) and body["message"] not in str(saved)
        assert [e['type'] for e in saved['events']].count('agent.tool_call') == 1
