# Use the official Python image as the base image
FROM python:3.11.8-slim-bullseye

# Set the working directory in the container
WORKDIR /app

# Copy the requirements.txt file to the container
COPY requirements.txt .

# Install the Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Install gunicorn
RUN pip install --no-cache-dir gunicorn

# Copy the application code to the container
COPY . .

# Expose the port on which the application will run
EXPOSE 6000

# Set environment variables
ENV LOG_TO_CONSOLE=true

# Run the application with shorter timeouts
# 15 seconds is enough for the worker timeout, since our operations timeout after 8 seconds
CMD ["gunicorn", "-w", "4", "--timeout", "15", "--keep-alive", "5", "--log-level", "info", "-b", "0.0.0.0:6000", "app:create_app()"]