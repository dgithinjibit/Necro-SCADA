FROM python:3.11-slim

WORKDIR /workspace

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source code
COPY src/ ./src/
COPY programs/ ./programs/
COPY population/ ./population/

# Expose API port
EXPOSE 5002

# Run the MOSES server
CMD ["python", "src/moses_server.py"]