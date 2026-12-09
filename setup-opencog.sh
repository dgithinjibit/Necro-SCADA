#!/bin/bash

echo "🔋 Setting up OpenCog Hyperon Ecosystem for Necro-SCADA..."

# Check if Docker is running
if ! docker info > /dev/null 2>&1; then
    echo "❌ Docker is not running. Please start Docker first."
    exit 1
fi

# Create necessary directories
echo "📁 Creating directory structure..."
mkdir -p brain/opencog brain/metta-scripts brain/atomspace-data
mkdir -p brain/pln/rules brain/pln/knowledge brain/pln/src
mkdir -p brain/moses/programs brain/moses/population brain/moses/src
mkdir -p config/mosquitto config/prometheus
mkdir -p data/mosquitto data/redis data/prometheus
mkdir -p log/mosquitto

# Pull Docker images
echo "🐳 Pulling Docker images..."
docker pull trueagi/hyperon:latest
docker pull opencog/atomspace:latest
docker pull eclipse-mosquitto:2
docker pull redis:7-alpine
docker pull prom/prometheus:latest

# Build custom images
echo "🔨 Building PLN and MOSES images..."
docker-compose build pln moses

# Start all services
echo "🚀 Starting OpenCog ecosystem..."
docker-compose up -d

# Wait for services to be ready
echo "⏳ Waiting for services to initialize..."
sleep 10

# Check service status
echo "📊 Service Status:"
docker-compose ps

echo ""
echo "✅ OpenCog ecosystem is running!"
echo ""
echo "🌐 Access Points:"
echo "   - Hyperon MeTTa: http://localhost:8080"
echo "   - Hyperon Jupyter: http://localhost:8888"
echo "   - AtomSpace API: http://localhost:5000"
echo "   - PLN Reasoning: http://localhost:5001"
echo "   - MOSES Evolution: http://localhost:5002"
echo "   - MQTT Broker: localhost:1883"
echo "   - Redis: localhost:6379"
echo "   - Prometheus: http://localhost:9090"
echo ""
echo "📝 Test the services:"
echo "   curl http://localhost:5001/api/v1/health"
echo "   curl http://localhost:5002/api/v1/health"
echo ""
echo "🛑 To stop: docker-compose down"
echo "📋 To view logs: docker-compose logs -f"