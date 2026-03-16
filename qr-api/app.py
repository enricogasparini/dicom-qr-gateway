import logging
from flask import Flask, jsonify
from flasgger import Swagger
import json

from api.routes import api_bp
from config import LOG_LEVEL, LOG_FORMAT, LOG_TO_CONSOLE
from __version__ import __version__

def configure_logging():
    """Configure logging for the application"""
    # Configure root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(LOG_LEVEL)
    
    # Remove any existing handlers to avoid duplicate logs
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)
    
    # Add console handler if enabled
    if LOG_TO_CONSOLE:
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(logging.Formatter(LOG_FORMAT))
        root_logger.addHandler(console_handler)
    
    # Configure pynetdicom logger to reduce verbosity unless debugging
    netdicom_logger = logging.getLogger('pynetdicom')
    netdicom_logger.setLevel(logging.WARNING)  # Only show warnings and errors by default

class ErrorHandlingMiddleware:
    """Middleware that catches all exceptions and returns JSON responses"""
    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        try:
            return self.app(environ, start_response)
        except Exception as e:
            # Log the error
            logging.error(f"Unhandled exception in WSGI: {str(e)}")
            
            # Prepare response
            response_data = {
                "operation": "API",
                "status": "error",
                "message": f"Internal server error: {str(e)}"
            }
            
            # Create WSGI response
            response_body = json.dumps(response_data).encode('utf-8')
            headers = [('Content-Type', 'application/json'), 
                       ('Content-Length', str(len(response_body)))]
            
            start_response('500 INTERNAL SERVER ERROR', headers)
            return [response_body]

def create_app():
    """Create and configure the Flask application"""
    # Configure logging
    configure_logging()
    
    # Create Flask app
    app = Flask(__name__)
    
    # Full Swagger configuration with all required fields
    swagger_config = {
        "headers": [],
        "specs": [
            {
                "endpoint": "apispec",
                "route": "/apispec.json",
                "rule_filter": lambda rule: True,
                "model_filter": lambda tag: True,
            }
        ],
        "static_url_path": "/flasgger_static",
        "swagger_ui": True,
        "specs_route": "/docs/"
    }
    
    swagger_template = {
        "info": {
            "title": "DICOM Query/Retrieve API",
            "description": "API for querying and retrieving DICOM images",
            "version": __version__
        }
    }
    
    # Initialize Swagger with the complete configuration
    Swagger(app, config=swagger_config, template=swagger_template)
    
    # Register blueprints
    app.register_blueprint(api_bp)
    
    # Global error handler for the Flask app
    @app.errorhandler(Exception)
    def handle_exception(e):
        logging.error(f"Unhandled exception in Flask: {str(e)}")
        return jsonify({
            "operation": "API",
            "status": "error",
            "message": f"Internal server error: {str(e)}"
        }), 500
    
    # Apply WSGI middleware for catching errors at the WSGI level
    app.wsgi_app = ErrorHandlingMiddleware(app.wsgi_app)
    
    return app

if __name__ == '__main__':
    app = create_app()
    app.run(host='0.0.0.0', port=6000, debug=False)