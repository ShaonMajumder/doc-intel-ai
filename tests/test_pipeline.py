import os, time
os.environ["LLM_FALLBACK_MODE"] = "true"
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_health_and_upload():
    assert client.get("/health").status_code == 200
    csv_data = b"invoice_number,subtotal,tax,total,currency\nINV-1001,200,30,230,USD\n"
    r = client.post("/api/documents/upload", files=[("files", ("inv1001.csv", csv_data, "text/csv"))])
    assert r.status_code == 200
    doc_id = r.json()["uploaded"][0]["id"]
    time.sleep(0.4)
    doc = client.get(f"/api/documents/{doc_id}").json()
    assert doc["status"] == "completed"
    sr = client.get("/api/search?q=INV-1001&mode=hybrid")
    assert sr.status_code == 200
