"""Example: query and retrieve studies via the /qr endpoint.

Uses only the Python standard library so no extra dependencies are
required to run the sample. Replace the values below with the address
of your gateway and the credentials of your PACS / AE titles.
"""

from __future__ import annotations

import json
import urllib.request

GATEWAY_URL = "http://localhost:8888/qr"

payload = {
    "pacs_ip": "127.0.0.1",
    "pacs_port": 4242,
    "pacs_ae_title": "ORTHANCA",
    "c_find_ae_title": "SCU",
    "c_move_ae_title": "ORTHANCB",
    "patient_id": "1112223333",
    "modalities": ["CR", "MR"],
    "max_years_old": 50,
    "max_results": 2,
}

if __name__ == "__main__":
    request = urllib.request.Request(
        GATEWAY_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        print(response.status)
        print(json.loads(response.read()))
