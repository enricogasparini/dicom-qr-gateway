FROM nginx:1.27-alpine

RUN rm /etc/nginx/conf.d/default.conf
COPY ./nginx/conf.d/dicom-qr-api.conf /etc/nginx/conf.d/dicom-qr-api.conf
