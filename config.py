import os
import logging
import socket

# DICOM settings
DICOM_DEBUG = os.getenv('DICOM_DEBUG', 'False').lower() == 'true'

# Connection settings
# Note: We're using socket's default timeout instead of pynetdicom's timeout
socket.setdefaulttimeout(int(os.getenv('CONNECTION_TIMEOUT', '10')))  # 10 seconds default

# Logging configuration
LOG_LEVEL = logging.DEBUG if DICOM_DEBUG else logging.INFO
LOG_TO_CONSOLE = os.getenv('LOG_TO_CONSOLE', 'False').lower() == 'true'

# Configure a default logging format
LOG_FORMAT = '%(asctime)s - %(name)s - %(levelname)s - %(message)s'