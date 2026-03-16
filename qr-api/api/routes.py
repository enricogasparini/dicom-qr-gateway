from flask import Blueprint, request, jsonify
from flasgger import swag_from

from services.dicom_service import perform_c_find, perform_c_move, filter_studies
from utils.validators import validate_request_payload
from __version__ import __version__
import logging

# Set up logger
logger = logging.getLogger(__name__)

api_bp = Blueprint('api', __name__)

# Log all requests
@api_bp.before_request
def log_request_info():
    logger.info(f"Request: {request.method} {request.path}")

# Log all responses
@api_bp.after_request
def log_response_info(response):
    logger.info(f"Response: {response.status_code}")
    return response

# Handle all exceptions that occur within the blueprint
@api_bp.errorhandler(Exception)
def handle_exception(e):
    """Return JSON instead of HTML for any exception in the API"""
    logger.error(f"Blueprint exception handler: {str(e)}")
    response = jsonify({
        "operation": "API",
        "status": "error",
        "message": f"Internal server error: {str(e)}"
    })
    response.status_code = 500
    return response

# Handle 404 errors
@api_bp.errorhandler(404)
def handle_404(e):
    """Return JSON instead of HTML for 404 errors"""
    logger.warning(f"Not found: {request.path}")
    response = jsonify({
        "operation": "API",
        "status": "error",
        "message": f"Resource not found: {request.path}"
    })
    response.status_code = 404
    return response

@api_bp.route('/qr', methods=['POST'])
@swag_from('qrApi.yml')
def qr_request():
    try:
        # Get the JSON Payload
        payload = request.json
        
        # Validate the JSON Payload
        validation_error = validate_request_payload(payload)
        if (validation_error):
            return jsonify({'error': validation_error}), 400
        
        # Extract validated parameters
        pacs_ip = payload.get('pacs_ip')
        pacs_port = payload.get('pacs_port')
        pacs_ae_title = payload.get('pacs_ae_title')
        c_find_ae_title = payload.get('c_find_ae_title')
        c_move_ae_title = payload.get('c_move_ae_title')
        patient_id = str(payload.get('patient_id'))
        modalities = payload.get('modalities')
        max_years_old = payload.get('max_years_old')
        max_results = payload.get('max_results')

        logger.info(f"Processing QR request for patient_id: {patient_id}, PACS: {pacs_ip}:{pacs_port}")

        # Perform the C-FIND operation with robust error handling
        try:
            find_response, find_results, find_event_message = perform_c_find(
                pacs_ip, pacs_port, pacs_ae_title, c_find_ae_title, patient_id, modalities
            )
            
            # If the find operation is not successful, return the event message
            if not find_response:
                logger.warning(f"C-FIND failed: {find_event_message}")
                return jsonify(find_event_message), 500
            
            # If no studies are found, return a warning
            if not find_results or not any(find_results):
                logger.info(f"No studies found for patient_id: {patient_id}")
                return jsonify({
                    "operation": "C-FIND", 
                    "status": "warning", 
                    "message": 'No studies found matching the query criteria', 
                    "patientid": patient_id
                }), 404
                
        except Exception as e:
            logger.error(f"Unexpected error during C-FIND: {str(e)}")
            return jsonify({
                "operation": "C-FIND",
                "status": "error",
                "message": f"Internal server error during C-FIND: {str(e)}"
            }), 500

        # Filter the studies by date and limit the results
        try:
            study_instance_uids = filter_studies(find_results, max_years_old=max_years_old, max_results=max_results)

            # If no study instance UIDs are found, return a warning
            if not study_instance_uids:
                logger.info(f"No applicable studies found for patient_id: {patient_id} after filtering")
                return jsonify({
                    "operation": "C-FIND", 
                    "status": "warning", 
                    "message": "No Study Instance UIDs found in the response after filtering",
                    "patientid": patient_id
                }), 404
            
            # Gather details for each filtered study
            study_details = []
            for ds in find_results:
                if ds and hasattr(ds, 'StudyInstanceUID') and ds.StudyInstanceUID in study_instance_uids:
                    study_details.append({
                        "PatientName": str(getattr(ds, "PatientName", "")),
                        "PatientID": getattr(ds, "PatientID", ""),
                        "DateOfBirth": getattr(ds, "PatientBirthDate", ""),
                        "StudyDescription": getattr(ds, "StudyDescription", ""),
                        "ModalitiesInStudy": getattr(ds, "ModalitiesInStudy", []),
                        "StudyDate": getattr(ds, "StudyDate", ""),
                        "StudyTime": getattr(ds, "StudyTime", ""),
                        "AccessionNumber": getattr(ds, "AccessionNumber", ""),
                        "ReferringPhysicianName": str(getattr(ds, "ReferringPhysicianName", "")),
                        "PerformingPhysicianName": str(getattr(ds, "PerformingPhysicianName", "")),
                        "InstitutionName": getattr(ds, "InstitutionName", "")
                    })
        except Exception as e:
            logger.error(f"Error filtering studies: {str(e)}")
            return jsonify({
                "operation": "C-FIND",
                "status": "error",
                "message": f"Error filtering studies: {str(e)}"
            }), 500
        
        # Perform the C-MOVE operation with robust error handling
        try:
            move_response, move_event_message = perform_c_move(
                pacs_ip, pacs_port, pacs_ae_title, c_move_ae_title, patient_id, study_instance_uids
            )
            move_event_message["study_details"] = study_details
            # Return the appropriate response based on the C-MOVE operation result
            if move_response:
                logger.info(f"C-MOVE successful for patient_id: {patient_id}")
                return jsonify(move_event_message), 200
            else: 
                logger.warning(f"C-MOVE completed with errors: {move_event_message}")
                return jsonify(move_event_message), 500
                
        except Exception as e:
            logger.error(f"Unexpected error during C-MOVE: {str(e)}")
            return jsonify({
                "operation": "C-MOVE",
                "status": "error",
                "message": f"Internal server error during C-MOVE: {str(e)}"
            }), 500

    # If an exception is raised, return a structured error message
    except Exception as e:
        logger.error(f"Unhandled exception in QR request: {str(e)}")
        return jsonify({
            "operation": "QR",
            "status": "error", 
            "message": f"Internal server error: {str(e)}"
        }), 500

@api_bp.route('/q', methods=['POST'])
@swag_from('qrApi.yml')
def q_request():
    try:
        payload = request.json
        validation_error = validate_request_payload(payload)
        if validation_error:
            return jsonify({'error': validation_error}), 400

        pacs_ip = payload.get('pacs_ip')
        pacs_port = payload.get('pacs_port')
        pacs_ae_title = payload.get('pacs_ae_title')
        c_find_ae_title = payload.get('c_find_ae_title')
        c_move_ae_title = payload.get('c_move_ae_title')  # Unused, validated
        patient_id = str(payload.get('patient_id'))
        modalities = payload.get('modalities')
        max_years_old = payload.get('max_years_old')
        max_results = payload.get('max_results')

        logger.info(f"Processing query-only request /q for patient_id: {patient_id}")

        # Perform C-FIND
        find_response, find_results, find_event_message = perform_c_find(
            pacs_ip, pacs_port, pacs_ae_title, c_find_ae_title, patient_id, modalities
        )
        if not find_response:
            logger.warning(f"C-FIND failed: {find_event_message}")
            return jsonify(find_event_message), 500

        if not find_results or not any(find_results):
            logger.info(f"No studies found for patient_id: {patient_id}")
            return jsonify({
                "operation": "C-FIND",
                "status": "warning",
                "message": "No studies found matching the query criteria",
                "patientid": patient_id
            }), 404

        # Filter studies
        try:
            study_instance_uids = filter_studies(find_results, max_years_old, max_results)
            if not study_instance_uids:
                logger.info(f"No applicable studies for {patient_id} after filtering")
                return jsonify({
                    "operation": "C-FIND",
                    "status": "warning",
                    "message": "No Study Instance UIDs found after filtering",
                    "patientid": patient_id
                }), 404
        except Exception as e:
            logger.error(f"Error filtering studies: {str(e)}")
            return jsonify({
                "operation": "C-FIND",
                "status": "error",
                "message": f"Error filtering studies: {str(e)}"
            }), 500

        # Gather study details
        study_details = []
        for ds in find_results:
            if ds and hasattr(ds, 'StudyInstanceUID') and ds.StudyInstanceUID in study_instance_uids:
                study_details.append({
                    "PatientName": str(getattr(ds, "PatientName", "")),
                    "PatientID": getattr(ds, "PatientID", ""),
                    "DateOfBirth": getattr(ds, "PatientBirthDate", ""),
                    "StudyDescription": getattr(ds, "StudyDescription", ""),
                    "ModalitiesInStudy": getattr(ds, "ModalitiesInStudy", []),
                    "StudyDate": getattr(ds, "StudyDate", ""),
                    "StudyTime": getattr(ds, "StudyTime", ""),
                    "AccessionNumber": getattr(ds, "AccessionNumber", ""),
                    "ReferringPhysicianName": str(getattr(ds, "ReferringPhysicianName", "")),
                    "PerformingPhysicianName": str(getattr(ds, "PerformingPhysicianName", "")),
                    "InstitutionName": getattr(ds, "InstitutionName", "")
                })

        # Return the study details (no move operation)
        return jsonify({
            "operation": "C-FIND",
            "status": "ok",
            "patientid": patient_id,
            "study_details": study_details
        }), 200

    except Exception as e:
        logger.error(f"Unhandled exception in /q request: {str(e)}")
        return jsonify({
            "operation": "Q",
            "status": "error",
            "message": f"Internal server error: {str(e)}"
        }), 500

@api_bp.route('/health', methods=['GET'])
def health_check():
    """
    Health check endpoint for monitoring
    ---
    tags:
      - System
    responses:
      200:
        description: Service health status
        schema:
          type: object
          properties:
            status:
              type: string
              description: Health status (ok)
            message:
              type: string
              description: Health status message
    """
    return jsonify({
        "status": "ok",
        "message": "Service is healthy"
    }), 200

@api_bp.route('/version', methods=['GET'])
def version():
    """
    Get the current API version
    ---
    tags:
      - System
    responses:
      200:
        description: Version information
        schema:
          type: object
          properties:
            version:
              type: string
              description: The current version of the API
    """
    return jsonify({
        "version": __version__
    }), 200