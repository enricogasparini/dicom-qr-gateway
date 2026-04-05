"""Example: query and retrieve studies via the /qr endpoint.

Replace the values below with the address of your running gateway and
the credentials of your PACS / AE titles.
"""

from __future__ import annotations

import requests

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
    response = requests.post(GATEWAY_URL, json=payload, timeout=30)
    print(response.status_code)
    print(response.json())
