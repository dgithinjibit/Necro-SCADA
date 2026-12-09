FROM python:3.11-slim

WORKDIR /workspace

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source code
COPY src/ ./src/
COPY rules/ ./rules/
COPY knowledge/ ./knowledge/

# Expose API port
EXPOSE 5001

# Run the PLN server
CMD ["python", "src/pln_server.py"]