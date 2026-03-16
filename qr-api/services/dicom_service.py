from datetime import datetime, timedelta
import socket
import time
import threading
import queue
from pynetdicom import AE, evt
from pynetdicom.sop_class import (
    StudyRootQueryRetrieveInformationModelFind,
    StudyRootQueryRetrieveInformationModelMove
)
import pydicom
import logging

from services.logging_service import (
    setup_logging, parse_debug_output, 
    log_event, stop_logging, logger
)

# Configuration constants
SOCKET_TIMEOUT = 5  # 5 seconds socket timeout
OPERATION_TIMEOUT = 10  # 10 seconds operation timeout

def handle_event(event):
    """
    Handle DICOM network events.
    
    Args:
        event: The DICOM network event
        
    Yields:
        tuple: (status, identifier) for each response
    """
    if isinstance(event, evt.EVT_C_FIND):
        responses = evt.default_handler_find(event)
    elif isinstance(event, evt.EVT_C_MOVE):
        responses = evt.default_handler_move(event)
    else:
        return

    for (status, identifier) in responses:
        if status:
            logger.info('Query status: 0x{0:04x}'.format(status.Status))
        if identifier:
            logger.info('Query identifiers:')
            for element in identifier:
                logger.info(element)
        yield (status, identifier)

# Event handlers for DICOM operations
handlers = [(evt.EVT_C_FIND, handle_event), (evt.EVT_C_MOVE, handle_event)]

def perform_operation_with_timeout(operation_func, timeout, *args, **kwargs):
    """
    Execute a function with a strict timeout.
    
    Args:
        operation_func: Function to execute
        timeout: Timeout in seconds
        *args, **kwargs: Arguments to pass to the function
        
    Returns:
        The result of the function, or a timeout error
    """
    result_queue = queue.Queue()
    
    def worker():
        try:
            result = operation_func(*args, **kwargs)
            result_queue.put(result)
        except Exception as e:
            logger.error(f"Operation {operation_func.__name__} failed: {str(e)}")
            # Create an appropriate error response based on the operation
            operation_name = operation_func.__name__.upper() if hasattr(operation_func, '__name__') else "OPERATION"
            if "c_find" in operation_func.__name__:
                result_queue.put((False, [], {
                    "operation": "C-FIND", 
                    "status": "error", 
                    "message": f"Error in C-FIND operation: {str(e)}"
                }))
            elif "c_move" in operation_func.__name__:
                result_queue.put((False, {
                    "operation": "C-MOVE", 
                    "status": "error", 
                    "message": f"Error in C-MOVE operation: {str(e)}"
                }))
            else:
                result_queue.put((False, None, {
                    "operation": operation_name, 
                    "status": "error", 
                    "message": f"Operation failed: {str(e)}"
                }))
    
    # Start the worker thread
    thread = threading.Thread(target=worker)
    thread.daemon = True
    thread.start()
    
    # Wait for the specified timeout
    thread.join(timeout)
    
    # If the thread is still alive, the operation is taking too long
    if thread.is_alive():
        logger.warning(f"Operation {operation_func.__name__} timed out after {timeout} seconds")
        
        # Determine the operation type for proper error message
        if "c_find" in operation_func.__name__:
            return False, [], {
                "operation": "C-FIND", 
                "status": "error", 
                "message": f"Operation timed out after {timeout} seconds"
            }
        elif "c_move" in operation_func.__name__:
            return False, {
                "operation": "C-MOVE", 
                "status": "error", 
                "message": f"Operation timed out after {timeout} seconds"
            }
        else:
            operation_name = operation_func.__name__.upper() if hasattr(operation_func, '__name__') else "OPERATION"
            return False, None, {
                "operation": operation_name, 
                "status": "error", 
                "message": f"Operation timed out after {timeout} seconds"
            }
    
    # Get the result (or the exception result)
    if not result_queue.empty():
        return result_queue.get()
    else:
        # This should not happen but is a safety net
        logger.error(f"Operation {operation_func.__name__} completed but no result was returned")
        return False, None, {
            "operation": "UNKNOWN", 
            "status": "error", 
            "message": "Operation completed but no result was returned"
        }

def _perform_c_find_internal(pacs_ip, pacs_port, pacs_ae_title, c_find_ae_title, patient_id, modalities=None):
    """
    Internal function to perform a C-FIND operation.
    This is wrapped by perform_c_find to add timeout handling.
    """
    log_capture_string, stream_handler = setup_logging()  # Start logging

    find_aggregated_responses = []  # Create an empty array to store the responses
    
    if modalities is None or not modalities:  # Check if modalities is None or empty array
        modalities = ['']  # If so, set it to an array with an empty string
    
    # Set a default socket timeout (helps handle connection issues)
    original_timeout = socket.getdefaulttimeout()
    socket.setdefaulttimeout(SOCKET_TIMEOUT)  # Short socket timeout
    
    try:
        for modality in modalities:
            find_query = pydicom.Dataset() 
            find_query.PatientID = patient_id
            find_query.PatientName = ''
            find_query.PatientBirthDate = ''
            find_query.StudyDescription = ''
            find_query.ModalitiesInStudy = ''
            find_query.StudyDate = ''
            find_query.StudyTime = ''
            find_query.AccessionNumber = ''
            find_query.ReferringPhysicianName = ''
            find_query.PerformingPhysicianName = ''
            find_query.InstitutionName = ''
            find_query.StudyInstanceUID = ''
            find_query.QueryRetrieveLevel = 'STUDY'
            if modality:
                find_query.ModalitiesInStudy = [modality]  # Set the ModalitiesInStudy attribute to the specified modality

            try:
                find_ae = AE(ae_title=c_find_ae_title)  # Create a new Application Entity with the specified AE title
                find_ae.add_requested_context(StudyRootQueryRetrieveInformationModelFind)
                
                # Attempt to establish the association with better error handling
                try:
                    find_assoc = find_ae.associate(pacs_ip, int(pacs_port), ae_title=pacs_ae_title)
                except (OSError, ConnectionRefusedError, socket.timeout, socket.error) as e:
                    logger.warning(f"Network error connecting to PACS at {pacs_ip}:{pacs_port}: {str(e)}")
                    event_message = log_event("C-FIND", "error", f"Network error connecting to PACS: {str(e)}")
                    stop_logging(stream_handler)
                    return False, find_aggregated_responses, event_message
                except Exception as e:
                    logger.error(f"Unexpected error when connecting to PACS: {str(e)}")
                    event_message = log_event("C-FIND", "error", f"Unexpected error when connecting to PACS: {str(e)}")
                    stop_logging(stream_handler)
                    return False, find_aggregated_responses, event_message

                if find_assoc.is_established:  # Check if the association is established
                    try:
                        find_response = find_assoc.send_c_find(find_query, StudyRootQueryRetrieveInformationModelFind)
                        
                        for (status, dataset) in find_response:  # Iterate over the response items
                            # Convert PersonName objects to strings
                            if hasattr(dataset, 'PatientName'):
                                dataset.PatientName = str(dataset.PatientName)
                            if hasattr(dataset, 'ReferringPhysicianName'):
                                dataset.ReferringPhysicianName = str(dataset.ReferringPhysicianName)
                            if hasattr(dataset, 'PerformingPhysicianName'):
                                dataset.PerformingPhysicianName = str(dataset.PerformingPhysicianName)
                            find_aggregated_responses.append(dataset)  # Append the dataset to the responses array
                            try:  # Try to check the status of the response
                                if status.Status not in [0x0000, 0xFF00]:  # Check if the status is not 'Success' or 'Pending'
                                    event_message = log_event("C-FIND", "error", "Received Status: 0x{0:04x}".format(status.Status))
                                    stop_logging(stream_handler)  # Stop logging
                                    return False, find_aggregated_responses, event_message
                            except:  # If the status cannot be checked
                                event_message = log_event("C-FIND", "error", "Operation did not connect, was rejected or aborted")
                                stop_logging(stream_handler)  # Stop logging
                                return False, find_aggregated_responses, event_message
                        
                        # Release the association when done
                        try:
                            find_assoc.release()
                        except:
                            # Log but continue - not releasing cleanly isn't fatal
                            logger.warning("Failed to release association cleanly")
                            
                    except Exception as e:
                        logger.error(f"Error during C-FIND operation: {str(e)}")
                        try:
                            find_assoc.release()
                        except:
                            pass  # Already having issues, just continue
                        event_message = log_event("C-FIND", "error", f"Error during C-FIND operation: {str(e)}")
                        stop_logging(stream_handler)
                        return False, find_aggregated_responses, event_message
                
                else:  # If the association is not established
                    reason = parse_debug_output(log_capture_string)

                    if reason:
                        event_message = log_event("C-FIND", "error", "Association rejected. Reason: " + reason)
                    else:
                        event_message = log_event("C-FIND", "error", f"Could not establish association with PACS server at {pacs_ip}:{pacs_port}")
                        
                    stop_logging(stream_handler)  # Stop logging
                    return False, find_aggregated_responses, event_message
            
            except Exception as e:
                stop_logging(stream_handler)
                event_message = log_event("C-FIND", "error", f"Error in C-FIND operation: {str(e)}")
                return False, find_aggregated_responses, event_message
        
        # If we get here, all modalities were processed without errors
        stop_logging(stream_handler)
        return True, find_aggregated_responses, str()
    
    except Exception as e:
        logger.error(f"Unexpected error in C-FIND operation: {str(e)}")
        stop_logging(stream_handler)
        event_message = log_event("C-FIND", "error", f"Unexpected error in C-FIND operation: {str(e)}")
        return False, find_aggregated_responses, event_message
    finally:
        # Restore the original socket timeout
        socket.setdefaulttimeout(original_timeout)

def perform_c_find(pacs_ip, pacs_port, pacs_ae_title, c_find_ae_title, patient_id, modalities=None):
    """
    Perform a C-FIND operation on a PACS server with timeout protection.
    
    Args:
        pacs_ip: IP address of the PACS server
        pacs_port: Port of the PACS server
        pacs_ae_title: AE title of the PACS server
        c_find_ae_title: AE title to use for the C-FIND operation
        patient_id: Patient ID to search for
        modalities: List of modalities to filter by
        
    Returns:
        tuple: (success, results, event_message)
    """
    logger.info(f"Starting C-FIND operation for patient {patient_id} at {pacs_ip}:{pacs_port}")
    
    return perform_operation_with_timeout(
        _perform_c_find_internal, 
        OPERATION_TIMEOUT,
        pacs_ip, pacs_port, pacs_ae_title, c_find_ae_title, patient_id, modalities
    )

def filter_studies(find_results, max_years_old=None, max_results=None):
    """
    Filter studies by date and limit the results.
    
    Args:
        find_results: Results from C-FIND operation
        max_years_old: Maximum age of studies in years
        max_results: Maximum number of studies to return
        
    Returns:
        list: Filtered study instance UIDs
    """
    # Handle empty results
    if not find_results:
        return []
    
    # Calculate the date of the oldest study we want to include
    oldest_study_date = (datetime.now() - timedelta(days=max_years_old*365 if max_years_old else 0)).date()

    # Filter the studies by max_years_old
    study_instance_uids = [ds for ds in find_results 
                           if ds is not None 
                           and hasattr(ds, 'StudyInstanceUID') 
                           and (max_years_old is None or 
                                (hasattr(ds, 'StudyDate') and 
                                 datetime.strptime(ds.StudyDate, '%Y%m%d').date() >= oldest_study_date))]

    # If max_results is provided, sort the studies by date and limit the results
    if max_results is not None:
        # Sort the studies by StudyDate in descending order
        sorted_studies = sorted([ds for ds in study_instance_uids if hasattr(ds, 'StudyDate')],
                                key=lambda ds: datetime.strptime(ds.StudyDate, '%Y%m%d'), reverse=True)
        
        # Limit the results to max_results
        study_instance_uids = [ds for ds in sorted_studies[:max_results]]

    return [ds.StudyInstanceUID for ds in study_instance_uids if hasattr(ds, 'StudyInstanceUID')]

def _perform_c_move_internal(pacs_ip, pacs_port, pacs_ae_title, c_move_ae_title, patient_id, study_instance_uids):
    """
    Internal function to perform a C-MOVE operation.
    This is wrapped by perform_c_move to add timeout handling.
    """
    log_capture_string, stream_handler = setup_logging()  # Start logging
    
    # Set a default socket timeout (helps handle connection issues)
    original_timeout = socket.getdefaulttimeout()
    socket.setdefaulttimeout(SOCKET_TIMEOUT)  # Short socket timeout
    
    try:
        try:
            move_ae = AE(ae_title=c_move_ae_title)  # Create a new Application Entity with the specified AE title
            move_ae.add_requested_context(StudyRootQueryRetrieveInformationModelMove)
            
            # Attempt to establish the association with better error handling
            try:
                move_assoc = move_ae.associate(pacs_ip, int(pacs_port), ae_title=pacs_ae_title)
            except (OSError, ConnectionRefusedError, socket.timeout, socket.error) as e:
                logger.warning(f"Network error connecting to PACS at {pacs_ip}:{pacs_port}: {str(e)}")
                event_message = log_event("C-MOVE", "error", f"Network error connecting to PACS: {str(e)}")
                stop_logging(stream_handler)
                return False, event_message
            except Exception as e:
                logger.error(f"Unexpected error when connecting to PACS: {str(e)}")
                event_message = log_event("C-MOVE", "error", f"Unexpected error when connecting to PACS: {str(e)}")
                stop_logging(stream_handler)
                return False, event_message

            if move_assoc.is_established:  # Check if the association is established
                all_responses = []  # Create an empty array to store the responses
                
                for study_instance_uid in study_instance_uids:  # Iterate over the study instance UIDs
                    try:
                        move_query = pydicom.Dataset()
                        move_query.PatientID = patient_id
                        move_query.QueryRetrieveLevel = 'STUDY'
                        move_query.StudyInstanceUID = study_instance_uid

                        move_responses = move_assoc.send_c_move(move_query, c_move_ae_title, StudyRootQueryRetrieveInformationModelMove)
                        
                        for (status, study_instance_uid) in move_responses:  # Iterate over the response items
                            if status:
                                all_responses.append({'StudyInstanceUID': study_instance_uid, 'Status': status.Status})
                            else:
                                all_responses.append({'StudyInstanceUID': study_instance_uid, 'Status': 'No response'})
                    
                    except Exception as e:
                        logger.warning(f"Error during C-MOVE for StudyInstanceUID {study_instance_uid}: {str(e)}")
                        all_responses.append({'StudyInstanceUID': study_instance_uid, 'Status': 'Error: ' + str(e)})

                # Release the association when done
                try:
                    move_assoc.release()
                except:
                    # Log but continue - not releasing cleanly isn't fatal
                    logger.warning("Failed to release association cleanly")
                
                success_count = sum(1 for response in all_responses 
                                  if isinstance(response['Status'], int) and response['Status'] == 0x0000)
                
                event_message = log_event(
                    "C-MOVE",
                    "ok" if success_count == len(study_instance_uids) else "error",
                    "Operation completed successfully" if success_count == len(study_instance_uids) else "Operation completed with errors"
                )
                event_message.update({
                    "success_count": success_count,
                    "total_count": len(study_instance_uids),
                    "patient_id": patient_id
                })

                stop_logging(stream_handler)  # Stop logging
                
                if success_count == len(study_instance_uids):  # Check if the number of successful responses is equal to the number of study instance UIDs
                    return True, event_message       
                else:
                    return False, event_message
            else:  # If the association is not established
                reason = parse_debug_output(log_capture_string)
                if reason:
                    event_message = log_event("C-MOVE", "error", "Association rejected. Reason: " + reason)
                else:
                    event_message = log_event("C-MOVE", "error", f"Could not establish association with PACS server at {pacs_ip}:{pacs_port}")
                
                stop_logging(stream_handler)  # Stop logging
                return False, event_message
                
        except Exception as e:
            stop_logging(stream_handler)
            event_message = log_event("C-MOVE", "error", f"Error in C-MOVE operation: {str(e)}")
            return False, event_message
            
    except Exception as e:
        logger.error(f"Unexpected error in C-MOVE operation: {str(e)}")
        stop_logging(stream_handler)
        event_message = log_event("C-MOVE", "error", f"Unexpected error in C-MOVE operation: {str(e)}")
        return False, event_message
    finally:
        # Restore the original socket timeout
        socket.setdefaulttimeout(original_timeout)

def perform_c_move(pacs_ip, pacs_port, pacs_ae_title, c_move_ae_title, patient_id, study_instance_uids):
    """
    Perform a C-MOVE operation on a PACS server with timeout protection.
    
    Args:
        pacs_ip: IP address of the PACS server
        pacs_port: Port of the PACS server
        pacs_ae_title: AE title of the PACS server
        c_move_ae_title: AE title to use for the C-MOVE operation
        patient_id: Patient ID to move studies for
        study_instance_uids: List of study instance UIDs to move
        
    Returns:
        tuple: (success, event_message)
    """
    logger.info(f"Starting C-MOVE operation for patient {patient_id} at {pacs_ip}:{pacs_port}")
    
    return perform_operation_with_timeout(
        _perform_c_move_internal, 
        OPERATION_TIMEOUT,
        pacs_ip, pacs_port, pacs_ae_title, c_move_ae_title, patient_id, study_instance_uids
    )