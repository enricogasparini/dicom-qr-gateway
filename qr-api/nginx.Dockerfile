FROM nginx:latest

# Remove the default nginx configuration
RUN rm /etc/nginx/conf.d/default.conf

# Copy your custom nginx configuration
COPY ./nginx/conf.d/dicom-qr-api.conf /etc/nginx/conf.d/dicom-qr-api.conf