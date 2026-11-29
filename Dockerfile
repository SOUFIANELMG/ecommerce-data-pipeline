
# Base Python image
FROM python:3.12-slim

# Working directory inside container
WORKDIR /app

# Copy Python dependencies
COPY requirements.txt .

# Install dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Copy ETL source code
COPY src/ ./src/

# Default command
CMD ["python", "src/incremental_etl.py"]
