import logging
import io

# Get the logger of the pynetdicom library
logger = logging.getLogger('pynetdicom')

def setup_logging():
    """
    Set up logging for pynetdicom operations.
    Returns a StringIO buffer for capturing log output.
    """
    log_capture_string = io.StringIO()  # Create a string buffer
    stream_handler = logging.StreamHandler(log_capture_string)  # Create a stream handler
    logger.setLevel(logging.DEBUG)  # Set the logger level to DEBUG
    logger.addHandler(stream_handler)  # Add the stream handler to the logger
    return log_capture_string, stream_handler  # Return the string buffer and handler

def parse_debug_output(log_capture_string):
    """
    Parse debug output to find rejection reasons.
    
    Args:
        log_capture_string: StringIO buffer containing log output
        
    Returns:
        str: Reason for rejection, if found
    """
    debug_output = log_capture_string.getvalue()  # Get the debug output from the string buffer
    # Parse the debug output to find the reason for the rejection
    reason = None
    for line in debug_output.split('\n'):
        if 'Reason:' in line:
            reason = line.split('Reason:')[1].strip()
    return reason

def log_event(operation, status, message):
    """
    Create a standardized event log message.
    
    Args:
        operation: The DICOM operation (e.g., "C-FIND", "C-MOVE")
        status: The status of the operation (e.g., "ok", "error")
        message: A description of the event
        
    Returns:
        dict: A structured log message
    """
    event_message = {
        "operation": operation,
        "status": status,
        "message": message
    }
    return event_message

def stop_logging(stream_handler):
    """
    Stop logging by removing the handler from the logger.
    
    Args:
        stream_handler: The logging handler to remove
    """
    logger.removeHandler(stream_handler)  # Remove the stream handler from the logger