import ipaddress

def validate_request_payload(payload):
    """
    Validate the request payload for the DICOM QR API.
    
    Args:
        payload: The request payload to validate
        
    Returns:
        str: Error message if validation fails, None if validation passes
    """
    # Extract fields from payload
    pacs_ip = payload.get('pacs_ip')
    pacs_port = payload.get('pacs_port')
    pacs_ae_title = payload.get('pacs_ae_title')
    c_find_ae_title = payload.get('c_find_ae_title')
    c_move_ae_title = payload.get('c_move_ae_title')
    patient_id = payload.get('patient_id')
    
    # Check if any required fields are missing
    if not all([pacs_ip, pacs_port, pacs_ae_title, c_find_ae_title, c_move_ae_title, patient_id]):
        return 'Missing required fields'

    # Validate the PACS IP address
    try:
        ipaddress.ip_address(pacs_ip)
    except ValueError:
        return 'Invalid PACS IP address'

    # Validate the PACS port
    if not (str(pacs_port).isdigit() and 100 <= int(pacs_port) <= 65535):
        return 'Invalid PACS port'
    
    # Validate the AE titles
    if not all([len(ae_title) <= 16 for ae_title in [pacs_ae_title, c_find_ae_title, c_move_ae_title]]):
        return 'AE titles must be 16 characters or less'
    
    # Check if patient_id contains the "*" character or exceeds the DICOM character limit
    patient_id_str = str(patient_id)
    if '*' in patient_id_str or len(patient_id_str) > 64:
        return 'Invalid patient_id'
    
    # All validations passed
    return None