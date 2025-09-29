# # Use official Python base image
# FROM python:3.10-slim

# # Set the working directory
# WORKDIR /app

# # Install dependencies
# COPY requirements.txt .
# RUN pip install --no-cache-dir -r requirements.txt

# # Copy the rest of the app
# COPY . .

# # Expose the port Dash will run on
# EXPOSE 8080

# # Run your Dash app
# CMD ["python", "Forecast.py"]

# Use official Python base image
FROM python:3.10-slim

# Set environment variables to prevent Python from writing .pyc files and buffering stdout/stderr
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Set working directory
WORKDIR /app

# Install system dependencies (optional: ensures compatibility with some Python packages)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Expose the port used by Dash
EXPOSE 8081

# Command to run the Dash app
# CMD ["python", "Forecast.py"]
# CMD ["gunicorn", "-b", "0.0.0.0:8080", "Forecast:app"]
# CMD ["gunicorn", "-b", "0.0.0.0:8080", "Forecast:app.server"]

CMD ["gunicorn", "-b", "0.0.0.0:8080", "Forecast:server"]


