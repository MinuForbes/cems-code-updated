#!/bin/bash

# Set variables
PROJECT_ID=eversense-4
IMAGE_NAME=cems-forecast-application-v3
REGION=asia-south1

# Enable required services
gcloud services enable cloudbuild.googleapis.com run.googleapis.com artifactregistry.googleapis.com

# Build and push Docker image to Artifact Registry (recommended)
gcloud builds submit --tag asia-south1-docker.pkg.dev/$PROJECT_ID/docker-repo/$IMAGE_NAME

# Deploy to Cloud Run with high memory, CPU, and timeout
gcloud run deploy $IMAGE_NAME \
  --image asia-south1-docker.pkg.dev/$PROJECT_ID/docker-repo/$IMAGE_NAME \
  --platform managed \
  --region $REGION \
  --allow-unauthenticated \
  --port 8080 \
  --memory 32Gi \
  --cpu 8 \
  --timeout 3600 \
  --max-instances 500 \
  --concurrency 1
