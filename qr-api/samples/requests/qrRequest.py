import requests

# API endpoint URL
url = 'http://localhost:8080/q'

pacs_ip = '172.18.0.5'
pacs_port = 4242
pacs_ae_title = 'ORTHANCA'
c_find_ae_title = 'SCU'
c_move_ae_title = 'ORTHANCB'
patient_id = "1112223333" # Patient ID to query
modalities = ["CR","MR"]  # Optional: specify modalities, or leave it as an empty list
max_years_old = 50  # Optional: specify the maximum age of the studies in years
max_results = 2  # Optional: specify the maximum number of results to return

# JSON payload for the request
payload = {
    "pacs_ip" : pacs_ip,
    "pacs_port" : pacs_port,
    "pacs_ae_title" : pacs_ae_title,
    "c_find_ae_title" : c_find_ae_title,
    "c_move_ae_title" : c_move_ae_title,
    "patient_id": patient_id,
    "modalities": modalities,
    "max_years_old": max_years_old,  # Optional: specify the maximum age of the studies in years
    "max_results": max_results  # Optional: specify the maximum number of results to return
}

# Send POST request to the server
response = requests.post(url, json=payload)

# Print the response
print(response.json())